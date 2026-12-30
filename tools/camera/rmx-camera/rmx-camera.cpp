// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * rmx-camera - Native GTK4 + Libadwaita + libcamera app for realme V5 (RMX2111).
 *
 * Features:
 *  - Discovers all libcamera cameras (s5kgm1st, hi846, gc02k0, ov02b1b, s5k3p9sp)
 *  - Hardware-accelerated GLES2 YVU420/YUV420/NV12 viewfinder preview with rotation
 *  - Tap-to-focus via libcamera AfWindows + AfTriggerStart
 *  - Full-resolution still capture rotated upright and saved as JPEG via libjpeg
 *  - Torch toggle via /sys/class/leds/white:flash/brightness
 *  - CLI smoke test mode: rmx-camera --test-shot <path.jpg> [--camera <model>]
 */

#include <adwaita.h>
#include <epoxy/gl.h>
#include <gtk/gtk.h>
#include <jpeglib.h>

#include <libcamera/camera.h>
#include <libcamera/camera_manager.h>
#include <libcamera/control_ids.h>
#include <libcamera/formats.h>
#include <libcamera/framebuffer_allocator.h>
#include <libcamera/geometry.h>
#include <libcamera/property_ids.h>
#include <libcamera/request.h>
#include <libcamera/stream.h>

#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <deque>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

namespace fs = std::filesystem;
using namespace libcamera;

namespace {

enum class YuvLayout {
	YVU420,
	YUV420,
	NV12,
};

struct CamInfo {
	std::shared_ptr<Camera> cam;
	std::string model;
	std::string label;
	int rotation = 0;
	bool front = false;
	bool hasAf = false;
	Rectangle cropMax;
	int order = 100;
};

struct FrameData {
	int width = 0;
	int height = 0;
	int strideY = 0;
	int strideC = 0;
	int rotation = 0;
	bool mirror = false;
	YuvLayout layout = YuvLayout::YVU420;
	std::vector<uint8_t> y;
	std::vector<uint8_t> u;
	std::vector<uint8_t> v;
	std::vector<uint8_t> uv;
	uint64_t seq = 0;
};

constexpr const char *kFlashPath = "/sys/class/leds/white:flash/brightness";

void setTorch(bool on)
{
	std::ofstream f(kFlashPath);
	if (f.is_open())
		f << (on ? "128" : "0") << "\n";
}

bool torchAvailable()
{
	return access(kFlashPath, W_OK) == 0;
}

std::string cameraModel(const std::shared_ptr<Camera> &cam)
{
	const auto &props = cam->properties();
	if (auto m = props.get(properties::Model))
		return std::string(*m);
	return cam->id();
}

std::string friendlyLabel(const std::string &model, bool front, int &order)
{
	if (model == "s5kgm1st") {
		order = 0;
		return "主摄";
	}
	if (model == "hi846") {
		order = 1;
		return "超广角";
	}
	if (model == "gc02k0") {
		order = 2;
		return "微距";
	}
	if (model == "ov02b1b") {
		order = 3;
		return "黑白";
	}
	if (model == "s5k3p9sp") {
		order = 4;
		return "前置";
	}
	order = front ? 90 : 50;
	return model;
}

std::string photoOutputPath()
{
	const char *home = std::getenv("HOME");
	fs::path dir = fs::path(home ? home : "/tmp") / "Pictures" / "Camera";
	std::error_code ec;
	fs::create_directories(dir, ec);

	auto now = std::chrono::system_clock::now();
	std::time_t tt = std::chrono::system_clock::to_time_t(now);
	std::tm tm{};
	localtime_r(&tt, &tm);
	char name[64];
	std::snprintf(name, sizeof(name), "IMG_%04d%02d%02d_%02d%02d%02d.jpg",
		      tm.tm_year + 1900, tm.tm_mon + 1, tm.tm_mday,
		      tm.tm_hour, tm.tm_min, tm.tm_sec);
	return (dir / name).string();
}

inline uint8_t clampU8(int v)
{
	return static_cast<uint8_t>(std::clamp(v, 0, 255));
}

bool extractFrame(const FrameBuffer *fb, const StreamConfiguration &cfg,
		  int rotation, bool mirror, uint64_t seq, FrameData &out)
{
	const auto &planes = fb->planes();
	if (planes.empty())
		return false;

	YuvLayout layout = YuvLayout::YVU420;
	if (cfg.pixelFormat == formats::YUV420)
		layout = YuvLayout::YUV420;
	else if (cfg.pixelFormat == formats::NV12)
		layout = YuvLayout::NV12;
	else if (cfg.pixelFormat == formats::YVU420)
		layout = YuvLayout::YVU420;
	else
		return false;

	int w = static_cast<int>(cfg.size.width);
	int h = static_cast<int>(cfg.size.height);
	int strideY = static_cast<int>(cfg.stride);
	int strideC = (layout == YuvLayout::NV12) ? strideY : strideY / 2;

	/* Map unique fds cleanly */
	struct MappedFd {
		int fd;
		void *ptr;
		size_t len;
	};
	std::vector<MappedFd> maps;
	auto getMap = [&](int fd, size_t need) -> uint8_t * {
		for (auto &m : maps) {
			if (m.fd == fd && m.len >= need)
				return static_cast<uint8_t *>(m.ptr);
		}
		off_t fsz = lseek(fd, 0, SEEK_END);
		size_t len = (fsz > 0) ? static_cast<size_t>(fsz) : need;
		if (len < need)
			len = need;
		void *p = mmap(nullptr, len, PROT_READ, MAP_SHARED, fd, 0);
		if (p == MAP_FAILED)
			return nullptr;
		maps.push_back({ fd, p, len });
		return static_cast<uint8_t *>(p);
	};

	auto cleanup = [&]() {
		for (auto &m : maps)
			munmap(m.ptr, m.len);
	};

	out.width = w;
	out.height = h;
	out.strideY = w;
	out.strideC = (layout == YuvLayout::NV12) ? w : w / 2;
	out.rotation = rotation;
	out.mirror = mirror;
	out.layout = layout;
	out.seq = seq;

	size_t yBytes = static_cast<size_t>(w) * h;
	size_t cH = (h + 1) / 2;
	size_t cW = (w + 1) / 2;

	const auto &p0 = planes[0];
	uint8_t *base0 = getMap(p0.fd.get(), static_cast<size_t>(p0.offset) + static_cast<size_t>(strideY) * h);
	if (!base0) {
		cleanup();
		return false;
	}
	out.y.resize(yBytes);
	for (int row = 0; row < h; ++row) {
		std::memcpy(out.y.data() + static_cast<size_t>(row) * w,
			    base0 + p0.offset + static_cast<size_t>(row) * strideY,
			    w);
	}

	if (layout == YuvLayout::NV12) {
		size_t need = static_cast<size_t>(strideC) * cH;
		uint8_t *baseC = nullptr;
		size_t offC = 0;
		if (planes.size() >= 2) {
			offC = planes[1].offset;
			baseC = getMap(planes[1].fd.get(), offC + need);
		} else {
			offC = static_cast<size_t>(p0.offset) + static_cast<size_t>(strideY) * h;
			baseC = getMap(p0.fd.get(), offC + need);
		}
		if (!baseC) {
			cleanup();
			return false;
		}
		out.uv.resize(static_cast<size_t>(w) * cH);
		for (size_t row = 0; row < cH; ++row) {
			std::memcpy(out.uv.data() + row * w,
				    baseC + offC + row * strideC,
				    w);
		}
	} else {
		size_t planeBytes = static_cast<size_t>(strideC) * cH;
		uint8_t *base1 = nullptr;
		uint8_t *base2 = nullptr;
		size_t off1 = 0, off2 = 0;
		if (planes.size() >= 3) {
			off1 = planes[1].offset;
			off2 = planes[2].offset;
			base1 = getMap(planes[1].fd.get(), off1 + planeBytes);
			base2 = getMap(planes[2].fd.get(), off2 + planeBytes);
		} else {
			off1 = static_cast<size_t>(p0.offset) + static_cast<size_t>(strideY) * h;
			off2 = off1 + planeBytes;
			base1 = getMap(p0.fd.get(), off2 + planeBytes);
			base2 = base1;
		}
		if (!base1 || !base2) {
			cleanup();
			return false;
		}
		auto &dst1 = (layout == YuvLayout::YVU420) ? out.v : out.u;
		auto &dst2 = (layout == YuvLayout::YVU420) ? out.u : out.v;
		dst1.resize(cW * cH);
		dst2.resize(cW * cH);
		for (size_t row = 0; row < cH; ++row) {
			std::memcpy(dst1.data() + row * cW,
				    base1 + off1 + row * strideC, cW);
			std::memcpy(dst2.data() + row * cW,
				    base2 + off2 + row * strideC, cW);
		}
	}

	cleanup();
	return true;
}

bool saveFrameJpeg(const FrameData &f, const std::string &path, int quality = 92)
{
	int W = f.width;
	int H = f.height;
	int rot = ((f.rotation % 360) + 360) % 360;
	bool swapWH = (rot == 90 || rot == 270);
	int outW = swapWH ? H : W;
	int outH = swapWH ? W : H;
	int cW = (W + 1) / 2;

	FILE *fp = std::fopen(path.c_str(), "wb");
	if (!fp)
		return false;

	jpeg_compress_struct cinfo{};
	jpeg_error_mgr jerr{};
	cinfo.err = jpeg_std_error(&jerr);
	jpeg_create_compress(&cinfo);
	jpeg_stdio_dest(&cinfo, fp);

	cinfo.image_width = outW;
	cinfo.image_height = outH;
	cinfo.input_components = 3;
	cinfo.in_color_space = JCS_RGB;
	jpeg_set_defaults(&cinfo);
	jpeg_set_quality(&cinfo, quality, TRUE);
	jpeg_start_compress(&cinfo, TRUE);

	std::vector<uint8_t> rowBuf(static_cast<size_t>(outW) * 3);
	for (int oy = 0; oy < outH; ++oy) {
		for (int ox = 0; ox < outW; ++ox) {
			int mx = f.mirror ? (outW - 1 - ox) : ox;
			int sx = 0, sy = 0;
			if (rot == 90) {
				sx = oy;
				sy = H - 1 - mx;
			} else if (rot == 270) {
				sx = W - 1 - oy;
				sy = mx;
			} else if (rot == 180) {
				sx = W - 1 - mx;
				sy = H - 1 - oy;
			} else {
				sx = mx;
				sy = oy;
			}
			int yy = f.y[static_cast<size_t>(sy) * W + sx];
			int uu = 128, vv = 128;
			int cx = sx / 2, cy = sy / 2;
			if (f.layout == YuvLayout::NV12) {
				size_t idx = static_cast<size_t>(cy) * W + cx * 2;
				uu = f.uv[idx];
				vv = f.uv[idx + 1];
			} else {
				size_t idx = static_cast<size_t>(cy) * cW + cx;
				uu = f.u[idx];
				vv = f.v[idx];
			}
			int c = yy - 16;
			int d = uu - 128;
			int e = vv - 128;
			int r = (298 * c + 409 * e + 128) >> 8;
			int g = (298 * c - 100 * d - 208 * e + 128) >> 8;
			int b = (298 * c + 516 * d + 128) >> 8;
			rowBuf[static_cast<size_t>(ox) * 3 + 0] = clampU8(r);
			rowBuf[static_cast<size_t>(ox) * 3 + 1] = clampU8(g);
			rowBuf[static_cast<size_t>(ox) * 3 + 2] = clampU8(b);
		}
		JSAMPROW ptr = rowBuf.data();
		jpeg_write_scanlines(&cinfo, &ptr, 1);
	}

	jpeg_finish_compress(&cinfo);
	jpeg_destroy_compress(&cinfo);
	std::fclose(fp);
	return true;
}

std::string videoOutputPath()
{
	const char *home = std::getenv("HOME");
	fs::path dir = fs::path(home ? home : "/tmp") / "Videos" / "Camera";
	fs::create_directories(dir);
	std::time_t now = std::time(nullptr);
	std::tm tm{};
	localtime_r(&now, &tm);
	char name[64];
	std::snprintf(name, sizeof(name), "VID_%04d%02d%02d_%02d%02d%02d.mp4",
		      tm.tm_year + 1900, tm.tm_mon + 1, tm.tm_mday,
		      tm.tm_hour, tm.tm_min, tm.tm_sec);
	return (dir / name).string();
}

void frameToLinearNv12(const FrameData &f, std::vector<uint8_t> &nv12)
{
	size_t yBytes = static_cast<size_t>(f.width) * f.height;
	size_t cW = (f.width + 1) / 2;
	size_t cH = (f.height + 1) / 2;
	nv12.resize(yBytes + static_cast<size_t>(f.width) * cH);
	std::memcpy(nv12.data(), f.y.data(), yBytes);
	uint8_t *dst = nv12.data() + yBytes;
	if (f.layout == YuvLayout::NV12) {
		std::memcpy(dst, f.uv.data(), static_cast<size_t>(f.width) * cH);
	} else {
		for (size_t i = 0; i < cW * cH; ++i) {
			dst[i * 2 + 0] = f.u[i];
			dst[i * 2 + 1] = f.v[i];
		}
	}
}

class CameraEngine {
public:
	CameraEngine()
	{
		cm_ = std::make_unique<CameraManager>();
		if (cm_->start())
			throw std::runtime_error("Failed to start libcamera manager");

		for (auto &cam : cm_->cameras()) {
			CamInfo info;
			info.cam = cam;
			info.model = cameraModel(cam);
			const auto &props = cam->properties();
			if (auto rot = props.get(properties::Rotation))
				info.rotation = *rot;
			if (auto loc = props.get(properties::Location))
				info.front = (*loc == properties::CameraLocationFront);
			if (auto sc = props.get(properties::ScalerCropMaximum))
				info.cropMax = *sc;
			info.hasAf = cam->controls().count(&controls::AfTrigger) > 0;
			info.label = friendlyLabel(info.model, info.front, info.order);
			cameras_.push_back(std::move(info));
		}
		std::sort(cameras_.begin(), cameras_.end(),
			  [](const CamInfo &a, const CamInfo &b) {
				  return a.order < b.order;
			  });
	}

	~CameraEngine()
	{
		stopRecording();
		stop();
		cm_->stop();
	}

	const std::vector<CamInfo> &cameras() const { return cameras_; }
	int activeIndex() const { return activeIdx_; }
	bool isRecording() const { return recording_.load(); }
	uint64_t recordedFrames() const { return recFrames_.load(); }
	std::string recordingPath()
	{
		std::lock_guard<std::mutex> lk(recMutex_);
		return recPath_;
	}

	bool startRecording(const std::string &path, const std::string &codec = "h264",
			    int fps = 30, int bitrateMbps = 4)
	{
		if (activeIdx_ < 0 || !activeCam_ || recording_.load())
			return false;
		if (!config_ || config_->empty())
			return false;

		const StreamConfiguration &cfg = config_->at(0);
		int w = static_cast<int>(cfg.size.width) & ~1;
		int h = static_cast<int>(cfg.size.height) & ~1;
		if (w <= 0 || h <= 0)
			return false;

		/* MT6853 VENC caps coded height at 1088 (width 1920). Scale down
		 * proportionally when the camera stream exceeds that so we never
		 * get silently cropped to 1600x1088.
		 */
		int encW = w;
		int encH = h;
		if (encW > 1920 || encH > 1088) {
			double scale = std::min(1280.0 / encW, 960.0 / encH);
			encW = std::max(160, (static_cast<int>(std::lround(encW * scale)) + 8) & ~15);
			encH = std::max(128, (static_cast<int>(std::lround(encH * scale)) + 8) & ~15);
		}
		std::string vf;
		if (encW != w || encH != h)
			vf = " -vf scale=" + std::to_string(encW) + ":" +
			     std::to_string(encH) + ":flags=fast_bilinear";

		std::string enc = (codec == "hevc" || codec == "h265")
					  ? "hevc_v4l2m2m"
					  : "h264_v4l2m2m";
		char cmd[1024];
		std::snprintf(cmd, sizeof(cmd),
			      "/usr/bin/ffmpeg -y -loglevel error "
			      "-use_wallclock_as_timestamps 1 "
			      "-f rawvideo -pix_fmt nv12 -s %dx%d -i -%s "
			      "-vsync vfr -c:v %s -b:v %dM -g %d -pix_fmt nv12 -movflags +faststart \"%s\"",
			      w, h, vf.c_str(), enc.c_str(), bitrateMbps, fps, path.c_str());

		FILE *pipe = popen(cmd, "w");
		if (!pipe)
			return false;

		{
			std::lock_guard<std::mutex> lk(recMutex_);
			recPipe_ = pipe;
			recPath_ = path;
			recQueue_.clear();
			recStop_ = false;
			recFrames_ = 0;
			recStartTime_ = std::chrono::steady_clock::now();
		}
		recording_ = true;
		recThread_ = std::thread(&CameraEngine::recordLoop, this);
		return true;
	}

	bool stopRecording()
	{
		if (!recording_.exchange(false))
			return false;
		{
			std::lock_guard<std::mutex> lk(recMutex_);
			recStop_ = true;
		}
		recCv_.notify_all();
		if (recThread_.joinable())
			recThread_.join();
		int rc = -1;
		{
			std::lock_guard<std::mutex> lk(recMutex_);
			if (recPipe_) {
				rc = pclose(recPipe_);
				recPipe_ = nullptr;
			}
		}
		return rc == 0 && recFrames_.load() > 0;
	}

	int recordingSeconds()
	{
		if (!recording_.load())
			return 0;
		auto now = std::chrono::steady_clock::now();
		return static_cast<int>(
			std::chrono::duration_cast<std::chrono::seconds>(now - recStartTime_).count());
	}

	bool startViewfinder(int idx)
	{
		stop();
		if (idx < 0 || idx >= static_cast<int>(cameras_.size()))
			return false;
		activeIdx_ = idx;
		stillMode_ = false;
		return startStream(StreamRole::Viewfinder);
	}

	bool captureStill(const std::string &path)
	{
		if (activeIdx_ < 0 || activeIdx_ >= static_cast<int>(cameras_.size()))
			return false;
		stopRecording();
		int idx = activeIdx_;
		stop();
		stillMode_ = true;
		stillSaved_ = false;
		stillFrames_ = 0;
		stillPath_ = path;

		bool ok = startStream(StreamRole::StillCapture);
		if (!ok) {
			/* fallback: retry viewfinder */
			stillMode_ = false;
			startStream(StreamRole::Viewfinder);
			return false;
		}

		/* Wait up to 6s for settled still frame */
		auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(6);
		while (!stillDone_.load() && std::chrono::steady_clock::now() < deadline)
			std::this_thread::sleep_for(std::chrono::milliseconds(30));

		bool saved = stillSaved_.load();
		stop();
		stillMode_ = false;
		activeIdx_ = idx;
		return saved;
	}

	void stop()
	{
		if (!activeCam_)
			return;
		stopping_ = true;
		activeCam_->stop();
		activeCam_->requestCompleted.disconnect(this, &CameraEngine::onRequestComplete);
		requests_.clear();
		allocator_.reset();
		stream_ = nullptr;
		config_.reset();
		activeCam_->release();
		activeCam_.reset();
		stopping_ = false;
	}

	void triggerFocus(double normX, double normY)
	{
		std::lock_guard<std::mutex> lk(ctrlMutex_);
		if (activeIdx_ < 0 || !cameras_[activeIdx_].hasAf)
			return;
		const auto &crop = cameras_[activeIdx_].cropMax;
		if (crop.width == 0 || crop.height == 0)
			return;
		/* Convert normalized upright UI coordinates back to sensor coords */
		int rot = ((cameras_[activeIdx_].rotation % 360) + 360) % 360;
		bool mirror = cameras_[activeIdx_].front;
		double mx = mirror ? (1.0 - normX) : normX;
		double sx = mx, sy = normY;
		if (rot == 90) {
			sx = normY;
			sy = 1.0 - mx;
		} else if (rot == 270) {
			sx = 1.0 - normY;
			sy = mx;
		} else if (rot == 180) {
			sx = 1.0 - mx;
			sy = 1.0 - normY;
		}
		int bw = std::max(64, static_cast<int>(crop.width * 0.18));
		int bh = std::max(64, static_cast<int>(crop.height * 0.18));
		int rx = std::clamp(static_cast<int>(sx * crop.width) - bw / 2, 0,
				    static_cast<int>(crop.width) - bw);
		int ry = std::clamp(static_cast<int>(sy * crop.height) - bh / 2, 0,
				    static_cast<int>(crop.height) - bh);
		pendingFocusRect_ = Rectangle(rx, ry, bw, bh);
		pendingFocus_ = true;
	}

	bool latestFrame(FrameData &out, uint64_t &lastSeq)
	{
		std::lock_guard<std::mutex> lk(frameMutex_);
		if (!hasFrame_ || frame_.seq == lastSeq)
			return false;
		out = frame_;
		lastSeq = frame_.seq;
		return true;
	}

	int afState() const { return afState_.load(); }
	std::string statusText()
	{
		std::lock_guard<std::mutex> lk(frameMutex_);
		return lastSize_;
	}

private:
	bool startStream(StreamRole role)
	{
		auto &info = cameras_[activeIdx_];
		if (info.cam->acquire())
			return false;
		activeCam_ = info.cam;
		config_ = activeCam_->generateConfiguration({ role });
		if (!config_ || config_->empty()) {
			activeCam_->release();
			activeCam_.reset();
			return false;
		}

		StreamConfiguration &cfg = config_->at(0);
		if (config_->validate() == CameraConfiguration::Invalid) {
			activeCam_->release();
			activeCam_.reset();
			return false;
		}

		/* Ensure stride is populated via configure */
		if (activeCam_->configure(config_.get()) < 0) {
			activeCam_->release();
			activeCam_.reset();
			return false;
		}

		stream_ = cfg.stream();
		{
			std::lock_guard<std::mutex> lk(frameMutex_);
			char buf[64];
			std::snprintf(buf, sizeof(buf), "%ux%u", cfg.size.width, cfg.size.height);
			lastSize_ = buf;
		}

		allocator_ = std::make_unique<FrameBufferAllocator>(activeCam_);
		if (allocator_->allocate(stream_) < 0) {
			activeCam_->release();
			activeCam_.reset();
			return false;
		}

		const auto &buffers = allocator_->buffers(stream_);
		requests_.clear();
		for (const auto &buf : buffers) {
			auto req = activeCam_->createRequest();
			if (!req || req->addBuffer(stream_, buf.get()) < 0) {
				activeCam_->release();
				activeCam_.reset();
				return false;
			}
			requests_.push_back(std::move(req));
		}

		stillDone_ = false;
		stopping_ = false;
		afState_ = 0;
		activeCam_->requestCompleted.connect(this, &CameraEngine::onRequestComplete);

		if (activeCam_->start() < 0) {
			activeCam_->requestCompleted.disconnect(this, &CameraEngine::onRequestComplete);
			activeCam_->release();
			activeCam_.reset();
			return false;
		}

		for (auto &req : requests_)
			activeCam_->queueRequest(req.get());
		return true;
	}

	void onRequestComplete(Request *req)
	{
		if (req->status() == Request::RequestCancelled)
			return;

		const auto &buffers = req->buffers();
		auto it = buffers.find(stream_);
		if (it != buffers.end()) {
			const auto &info = cameras_[activeIdx_];
			const StreamConfiguration &cfg = config_->at(0);

			if (auto st = req->metadata().get(controls::AfState))
				afState_ = *st;

			if (stillMode_) {
				stillFrames_++;
				if (stillFrames_ >= 3 && !stillDone_.load()) {
					FrameData fd;
					if (extractFrame(it->second, cfg, info.rotation, info.front,
							 ++seq_, fd)) {
						stillSaved_ = saveFrameJpeg(fd, stillPath_, 92);
					}
					stillDone_ = true;
				}
			} else {
				FrameData fd;
				if (extractFrame(it->second, cfg, info.rotation, info.front,
						 ++seq_, fd)) {
					if (recording_.load()) {
						std::lock_guard<std::mutex> rk(recMutex_);
						if (!recStop_ && recQueue_.size() < 6) {
							recQueue_.push_back(fd);
							recCv_.notify_one();
						}
					}
					std::lock_guard<std::mutex> lk(frameMutex_);
					frame_ = std::move(fd);
					hasFrame_ = true;
				}
			}
		}

		if (stopping_.load() || (stillMode_ && stillDone_.load()))
			return;

		req->reuse(Request::ReuseBuffers);
		{
			std::lock_guard<std::mutex> lk(ctrlMutex_);
			if (pendingFocus_ && !stillMode_) {
				req->controls().set(controls::AfWindows,
						    Span<const Rectangle>(&pendingFocusRect_, 1));
				req->controls().set(controls::AfTrigger,
						    controls::AfTriggerStart);
				pendingFocus_ = false;
			}
		}
		activeCam_->queueRequest(req);
	}

	std::unique_ptr<CameraManager> cm_;
	std::vector<CamInfo> cameras_;
	std::shared_ptr<Camera> activeCam_;
	std::unique_ptr<CameraConfiguration> config_;
	std::unique_ptr<FrameBufferAllocator> allocator_;
	std::vector<std::unique_ptr<Request>> requests_;
	Stream *stream_ = nullptr;

	int activeIdx_ = -1;
	bool stillMode_ = false;
	int stillFrames_ = 0;
	std::atomic<bool> stillDone_{ false };
	std::atomic<bool> stillSaved_{ false };
	std::atomic<bool> stopping_{ false };
	std::string stillPath_;

	std::mutex frameMutex_;
	FrameData frame_;
	bool hasFrame_ = false;
	std::string lastSize_;
	uint64_t seq_ = 0;

	void recordLoop()
	{
		std::vector<uint8_t> nv12;
		while (true) {
			FrameData f;
			FILE *pipe = nullptr;
			{
				std::unique_lock<std::mutex> lk(recMutex_);
				recCv_.wait(lk, [&]() {
					return recStop_ || !recQueue_.empty();
				});
				if (recQueue_.empty())
					break;
				f = std::move(recQueue_.front());
				recQueue_.pop_front();
				pipe = recPipe_;
			}
			if (!pipe)
				continue;
			frameToLinearNv12(f, nv12);
			size_t written = std::fwrite(nv12.data(), 1, nv12.size(), pipe);
			if (written == nv12.size())
				recFrames_.fetch_add(1);
		}
	}

	std::mutex ctrlMutex_;
	bool pendingFocus_ = false;
	Rectangle pendingFocusRect_;
	std::atomic<int> afState_{ 0 };

	std::atomic<bool> recording_{ false };
	std::atomic<uint64_t> recFrames_{ 0 };
	std::mutex recMutex_;
	std::condition_variable recCv_;
	std::deque<FrameData> recQueue_;
	bool recStop_ = false;
	FILE *recPipe_ = nullptr;
	std::string recPath_;
	std::chrono::steady_clock::time_point recStartTime_;
	std::thread recThread_;
};

/* ---------- GLSL ES 2.0 YUV Preview Renderer ---------- */

constexpr const char *kVertSrc = R"(
attribute vec2 aPos;
attribute vec2 aTex;
varying vec2 vTex;
void main() {
    gl_Position = vec4(aPos, 0.0, 1.0);
    vTex = aTex;
}
)";

constexpr const char *kFragSrc = R"(
precision mediump float;
varying vec2 vTex;
uniform sampler2D uTexY;
uniform sampler2D uTexU;
uniform sampler2D uTexV;
uniform sampler2D uTexUV;
uniform int uIsNV12;
uniform int uRot;
uniform int uMirror;
uniform vec2 uScale;
void main() {
    vec2 p = (vTex - 0.5) * uScale + 0.5;
    if (p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) {
        gl_FragColor = vec4(0.0, 0.0, 0.0, 1.0);
        return;
    }
    if (uMirror != 0)
        p.x = 1.0 - p.x;
    vec2 s;
    if (uRot == 90)
        s = vec2(p.y, 1.0 - p.x);
    else if (uRot == 270)
        s = vec2(1.0 - p.y, p.x);
    else if (uRot == 180)
        s = vec2(1.0 - p.x, 1.0 - p.y);
    else
        s = p;

    float y = texture2D(uTexY, s).r - 0.0625;
    float u, v;
    if (uIsNV12 != 0) {
        vec2 uv = texture2D(uTexUV, s).ra;
        u = uv.x - 0.5;
        v = uv.y - 0.5;
    } else {
        u = texture2D(uTexU, s).r - 0.5;
        v = texture2D(uTexV, s).r - 0.5;
    }
    float r = 1.164 * y + 1.596 * v;
    float g = 1.164 * y - 0.391 * u - 0.813 * v;
    float b = 1.164 * y + 2.018 * u;
    gl_FragColor = vec4(clamp(vec3(r, g, b), 0.0, 1.0), 1.0);
}
)";

struct AppState {
	std::unique_ptr<CameraEngine> engine;
	AdwToastOverlay *toastOverlay = nullptr;
	GtkWidget *glArea = nullptr;
	GtkWidget *focusOverlay = nullptr;
	GtkWidget *statusLabel = nullptr;
	GtkWidget *shutterBtn = nullptr;
	GtkWidget *recordBtn = nullptr;
	std::vector<GtkWidget *> camBtns;
	bool torchOn = false;
	std::atomic<bool> capturing{ false };

	GLuint prog = 0;
	GLuint vbo = 0;
	GLuint texY = 0, texU = 0, texV = 0, texUV = 0;
	uint64_t drawnSeq = 0;
	FrameData curFrame;
	bool hasCurFrame = false;

	bool focusVisible = false;
	double focusX = 0.5, focusY = 0.5;
	std::chrono::steady_clock::time_point focusUntil;
	std::string lastPhoto;
};

static AppState *gApp = nullptr;

GLuint compileShader(GLenum type, const char *src)
{
	GLuint s = glCreateShader(type);
	glShaderSource(s, 1, &src, nullptr);
	glCompileShader(s);
	GLint ok = 0;
	glGetShaderiv(s, GL_COMPILE_STATUS, &ok);
	if (!ok) {
		char log[512];
		glGetShaderInfoLog(s, sizeof(log), nullptr, log);
		std::cerr << "Shader error: " << log << "\n";
	}
	return s;
}

void onGlRealize(GtkGLArea *area, gpointer userData)
{
	auto *app = static_cast<AppState *>(userData);
	gtk_gl_area_make_current(area);
	if (gtk_gl_area_get_error(area))
		return;

	GLuint vs = compileShader(GL_VERTEX_SHADER, kVertSrc);
	GLuint fs = compileShader(GL_FRAGMENT_SHADER, kFragSrc);
	app->prog = glCreateProgram();
	glAttachShader(app->prog, vs);
	glAttachShader(app->prog, fs);
	glBindAttribLocation(app->prog, 0, "aPos");
	glBindAttribLocation(app->prog, 1, "aTex");
	glLinkProgram(app->prog);
	glDeleteShader(vs);
	glDeleteShader(fs);

	const float quad[] = {
		-1.f, -1.f, 0.f, 1.f,
		 1.f, -1.f, 1.f, 1.f,
		-1.f,  1.f, 0.f, 0.f,
		 1.f,  1.f, 1.f, 0.f,
	};
	glGenBuffers(1, &app->vbo);
	glBindBuffer(GL_ARRAY_BUFFER, app->vbo);
	glBufferData(GL_ARRAY_BUFFER, sizeof(quad), quad, GL_STATIC_DRAW);

	auto mkTex = [](GLuint &t) {
		glGenTextures(1, &t);
		glBindTexture(GL_TEXTURE_2D, t);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
	};
	mkTex(app->texY);
	mkTex(app->texU);
	mkTex(app->texV);
	mkTex(app->texUV);
}

gboolean onGlRender(GtkGLArea *area, GdkGLContext *, gpointer userData)
{
	auto *app = static_cast<AppState *>(userData);
	glClearColor(0.f, 0.f, 0.f, 1.f);
	glClear(GL_COLOR_BUFFER_BIT);
	if (!app->hasCurFrame || !app->prog)
		return TRUE;

	const FrameData &f = app->curFrame;
	glPixelStorei(GL_UNPACK_ALIGNMENT, 1);

	glActiveTexture(GL_TEXTURE0);
	glBindTexture(GL_TEXTURE_2D, app->texY);
	glTexImage2D(GL_TEXTURE_2D, 0, GL_LUMINANCE, f.width, f.height, 0,
		     GL_LUMINANCE, GL_UNSIGNED_BYTE, f.y.data());

	int cW = (f.width + 1) / 2;
	int cH = (f.height + 1) / 2;
	bool isNV12 = (f.layout == YuvLayout::NV12);
	if (isNV12) {
		glActiveTexture(GL_TEXTURE3);
		glBindTexture(GL_TEXTURE_2D, app->texUV);
		glTexImage2D(GL_TEXTURE_2D, 0, GL_LUMINANCE_ALPHA, cW, cH, 0,
			     GL_LUMINANCE_ALPHA, GL_UNSIGNED_BYTE, f.uv.data());
	} else {
		glActiveTexture(GL_TEXTURE1);
		glBindTexture(GL_TEXTURE_2D, app->texU);
		glTexImage2D(GL_TEXTURE_2D, 0, GL_LUMINANCE, cW, cH, 0,
			     GL_LUMINANCE, GL_UNSIGNED_BYTE, f.u.data());
		glActiveTexture(GL_TEXTURE2);
		glBindTexture(GL_TEXTURE_2D, app->texV);
		glTexImage2D(GL_TEXTURE_2D, 0, GL_LUMINANCE, cW, cH, 0,
			     GL_LUMINANCE, GL_UNSIGNED_BYTE, f.v.data());
	}

	int vw = gtk_widget_get_width(GTK_WIDGET(area));
	int vh = gtk_widget_get_height(GTK_WIDGET(area));
	bool swapWH = (f.rotation == 90 || f.rotation == 270);
	float imgAspect = swapWH ? float(f.height) / float(f.width)
				 : float(f.width) / float(f.height);
	float viewAspect = (vh > 0) ? float(vw) / float(vh) : imgAspect;
	float sx = 1.f, sy = 1.f;
	if (viewAspect > imgAspect)
		sx = viewAspect / imgAspect;
	else
		sy = imgAspect / viewAspect;

	glUseProgram(app->prog);
	glUniform1i(glGetUniformLocation(app->prog, "uTexY"), 0);
	glUniform1i(glGetUniformLocation(app->prog, "uTexU"), 1);
	glUniform1i(glGetUniformLocation(app->prog, "uTexV"), 2);
	glUniform1i(glGetUniformLocation(app->prog, "uTexUV"), 3);
	glUniform1i(glGetUniformLocation(app->prog, "uIsNV12"), isNV12 ? 1 : 0);
	glUniform1i(glGetUniformLocation(app->prog, "uRot"), f.rotation);
	glUniform1i(glGetUniformLocation(app->prog, "uMirror"), f.mirror ? 1 : 0);
	glUniform2f(glGetUniformLocation(app->prog, "uScale"), sx, sy);

	glBindBuffer(GL_ARRAY_BUFFER, app->vbo);
	glEnableVertexAttribArray(0);
	glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 4 * sizeof(float), nullptr);
	glEnableVertexAttribArray(1);
	glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, 4 * sizeof(float),
			      reinterpret_cast<void *>(2 * sizeof(float)));
	glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
	return TRUE;
}

void onFocusDraw(GtkDrawingArea *, cairo_t *cr, int width, int height, gpointer userData)
{
	auto *app = static_cast<AppState *>(userData);
	if (!app->focusVisible)
		return;
	if (std::chrono::steady_clock::now() > app->focusUntil) {
		app->focusVisible = false;
		return;
	}
	int st = app->engine->afState();
	if (st == controls::AfStateFocused)
		cairo_set_source_rgba(cr, 0.2, 0.9, 0.3, 0.95);
	else if (st == controls::AfStateFailed)
		cairo_set_source_rgba(cr, 0.95, 0.25, 0.25, 0.95);
	else
		cairo_set_source_rgba(cr, 1.0, 0.85, 0.1, 0.95);

	cairo_set_line_width(cr, 2.5);
	double sz = std::min(width, height) * 0.16;
	cairo_rectangle(cr, app->focusX * width - sz / 2,
			app->focusY * height - sz / 2, sz, sz);
	cairo_stroke(cr);
}

void onTapFocus(GtkGestureClick *, int, double x, double y, gpointer userData)
{
	auto *app = static_cast<AppState *>(userData);
	int w = gtk_widget_get_width(app->focusOverlay);
	int h = gtk_widget_get_height(app->focusOverlay);
	if (w <= 0 || h <= 0)
		return;
	app->focusX = std::clamp(x / w, 0.0, 1.0);
	app->focusY = std::clamp(y / h, 0.0, 1.0);
	app->focusVisible = true;
	app->focusUntil = std::chrono::steady_clock::now() + std::chrono::seconds(3);
	app->engine->triggerFocus(app->focusX, app->focusY);
	gtk_widget_queue_draw(app->focusOverlay);
}

void updateCamButtons(AppState *app)
{
	int active = app->engine->activeIndex();
	for (size_t i = 0; i < app->camBtns.size(); ++i) {
		if (static_cast<int>(i) == active)
			gtk_widget_add_css_class(app->camBtns[i], "suggested-action");
		else
			gtk_widget_remove_css_class(app->camBtns[i], "suggested-action");
	}
	if (active >= 0 && app->statusLabel) {
		std::string txt = app->engine->cameras()[active].label + " · " +
				  app->engine->statusText();
		if (app->engine->isRecording()) {
			int sec = app->engine->recordingSeconds();
			char tbuf[32];
			std::snprintf(tbuf, sizeof(tbuf), "  ● %02d:%02d", sec / 60, sec % 60);
			txt += tbuf;
		}
		gtk_label_set_text(GTK_LABEL(app->statusLabel), txt.c_str());
	}
}

void showToast(AppState *app, const std::string &msg)
{
	AdwToast *t = adw_toast_new(msg.c_str());
	adw_toast_set_timeout(t, 2);
	adw_toast_overlay_add_toast(app->toastOverlay, t);
}

gboolean onFrameTick(gpointer userData)
{
	auto *app = static_cast<AppState *>(userData);
	if (!app->capturing.load()) {
		FrameData f;
		if (app->engine->latestFrame(f, app->drawnSeq)) {
			app->curFrame = std::move(f);
			app->hasCurFrame = true;
			gtk_gl_area_queue_render(GTK_GL_AREA(app->glArea));
		}
		if (app->focusVisible)
			gtk_widget_queue_draw(app->focusOverlay);
		if (app->engine->isRecording())
			updateCamButtons(app);
	}
	return G_SOURCE_CONTINUE;
}

struct CaptureResult {
	AppState *app;
	std::string path;
	bool ok;
};

gboolean onCaptureDone(gpointer data)
{
	auto *r = static_cast<CaptureResult *>(data);
	AppState *app = r->app;
	int idx = app->engine->activeIndex();
	app->engine->startViewfinder(idx);
	app->capturing = false;
	gtk_widget_set_sensitive(app->shutterBtn, TRUE);
	if (r->ok) {
		app->lastPhoto = r->path;
		showToast(app, "已保存: " + fs::path(r->path).filename().string());
	} else {
		showToast(app, "拍照失败");
	}
	if (app->recordBtn)
		gtk_widget_set_sensitive(app->recordBtn, TRUE);
	updateCamButtons(app);
	delete r;
	return G_SOURCE_REMOVE;
}

void onShutter(GtkButton *, gpointer userData)
{
	auto *app = static_cast<AppState *>(userData);
	if (app->engine->isRecording() || app->capturing.exchange(true))
		return;
	gtk_widget_set_sensitive(app->shutterBtn, FALSE);
	if (app->recordBtn)
		gtk_widget_set_sensitive(app->recordBtn, FALSE);
	std::string outPath = photoOutputPath();
	std::thread([app, outPath]() {
		bool ok = app->engine->captureStill(outPath);
		auto *res = new CaptureResult{ app, outPath, ok };
		g_idle_add(onCaptureDone, res);
	}).detach();
}

void onRecordToggle(GtkButton *, gpointer userData)
{
	auto *app = static_cast<AppState *>(userData);
	if (app->capturing.load())
		return;
	if (app->engine->isRecording()) {
		std::string path = app->engine->recordingPath();
		gtk_widget_set_sensitive(app->recordBtn, FALSE);
		std::thread([app, path]() {
			bool ok = app->engine->stopRecording();
			g_idle_add([](gpointer data) -> gboolean {
				auto *r = static_cast<CaptureResult *>(data);
				AppState *a = r->app;
				gtk_widget_set_sensitive(a->recordBtn, TRUE);
				gtk_widget_set_sensitive(a->shutterBtn, TRUE);
				gtk_widget_remove_css_class(a->recordBtn, "recording");
				for (auto *b : a->camBtns)
					gtk_widget_set_sensitive(b, TRUE);
				if (r->ok)
					showToast(a, "已保存录像: " + fs::path(r->path).filename().string());
				else
					showToast(a, "录像保存失败");
				updateCamButtons(a);
				delete r;
				return G_SOURCE_REMOVE;
			}, new CaptureResult{ app, path, ok });
		}).detach();
	} else {
		std::string path = videoOutputPath();
		if (app->engine->startRecording(path, "h264", 30, 4)) {
			gtk_widget_add_css_class(app->recordBtn, "recording");
			gtk_widget_set_sensitive(app->shutterBtn, FALSE);
			for (auto *b : app->camBtns)
				gtk_widget_set_sensitive(b, FALSE);
			showToast(app, "开始录像 (H.264 硬件编码)");
			updateCamButtons(app);
		} else {
			showToast(app, "启动录像失败");
		}
	}
}

void onSwitchCam(GtkButton *btn, gpointer userData)
{
	auto *app = static_cast<AppState *>(userData);
	if (app->capturing.load() || app->engine->isRecording())
		return;
	int idx = GPOINTER_TO_INT(g_object_get_data(G_OBJECT(btn), "cam-idx"));
	app->engine->startViewfinder(idx);
	app->focusVisible = false;
	updateCamButtons(app);
}

void onFlipFrontRear(GtkButton *, gpointer userData)
{
	auto *app = static_cast<AppState *>(userData);
	if (app->capturing.load())
		return;
	const auto &cams = app->engine->cameras();
	int cur = app->engine->activeIndex();
	bool curFront = (cur >= 0) ? cams[cur].front : false;
	for (size_t i = 0; i < cams.size(); ++i) {
		if (cams[i].front != curFront) {
			app->engine->startViewfinder(static_cast<int>(i));
			app->focusVisible = false;
			updateCamButtons(app);
			return;
		}
	}
}

void onToggleTorch(GtkToggleButton *btn, gpointer userData)
{
	auto *app = static_cast<AppState *>(userData);
	app->torchOn = gtk_toggle_button_get_active(btn);
	setTorch(app->torchOn);
}

void onOpenGallery(GtkButton *, gpointer userData)
{
	auto *app = static_cast<AppState *>(userData);
	if (app->lastPhoto.empty()) {
		const char *home = std::getenv("HOME");
		std::string dir = std::string(home ? home : "/tmp") + "/Pictures/Camera";
		std::string cmd = "xdg-open \"" + dir + "\" >/dev/null 2>&1 &";
		(void)std::system(cmd.c_str());
	} else {
		std::string cmd = "xdg-open \"" + app->lastPhoto + "\" >/dev/null 2>&1 &";
		(void)std::system(cmd.c_str());
	}
}

void onActivate(GtkApplication *gtkApp, gpointer userData)
{
	auto *app = static_cast<AppState *>(userData);

	GtkCssProvider *css = gtk_css_provider_new();
	gtk_css_provider_load_from_data(css,
		".shutter { border-radius: 999px; min-width: 72px; min-height: 72px; "
		"background: white; border: 4px solid rgba(255,255,255,0.55); }"
		".shutter:active { background: #cccccc; }"
		".rec-btn { border-radius: 999px; min-width: 48px; min-height: 48px; "
		"background: #c01c28; color: white; border: 2px solid rgba(255,255,255,0.5); }"
		".rec-btn.recording { background: #e01b24; border: 4px solid white; }"
		".cam-pill { border-radius: 999px; padding: 4px 10px; font-size: 13px; }"
		".overlay-bar { background: rgba(0,0,0,0.45); }",
		-1);
	gtk_style_context_add_provider_for_display(gdk_display_get_default(),
						   GTK_STYLE_PROVIDER(css),
						   GTK_STYLE_PROVIDER_PRIORITY_APPLICATION);
	g_object_unref(css);

	GtkWidget *win = adw_application_window_new(gtkApp);
	gtk_window_set_title(GTK_WINDOW(win), "相机");
	gtk_window_set_default_size(GTK_WINDOW(win), 432, 860);

	app->toastOverlay = ADW_TOAST_OVERLAY(adw_toast_overlay_new());
	adw_application_window_set_content(ADW_APPLICATION_WINDOW(win),
					   GTK_WIDGET(app->toastOverlay));

	GtkWidget *root = gtk_box_new(GTK_ORIENTATION_VERTICAL, 0);
	adw_toast_overlay_set_child(app->toastOverlay, root);

	/* Header bar with camera pills and torch toggle */
	GtkWidget *topBar = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 6);
	gtk_widget_set_margin_start(topBar, 8);
	gtk_widget_set_margin_end(topBar, 8);
	gtk_widget_set_margin_top(topBar, 6);
	gtk_widget_set_margin_bottom(topBar, 6);
	gtk_widget_add_css_class(topBar, "overlay-bar");
	gtk_box_append(GTK_BOX(root), topBar);

	GtkWidget *pillScroll = gtk_scrolled_window_new();
	gtk_scrolled_window_set_policy(GTK_SCROLLED_WINDOW(pillScroll),
				       GTK_POLICY_AUTOMATIC, GTK_POLICY_NEVER);
	gtk_widget_set_hexpand(pillScroll, TRUE);
	GtkWidget *pillBox = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 4);
	gtk_scrolled_window_set_child(GTK_SCROLLED_WINDOW(pillScroll), pillBox);
	gtk_box_append(GTK_BOX(topBar), pillScroll);

	const auto &cams = app->engine->cameras();
	for (size_t i = 0; i < cams.size(); ++i) {
		GtkWidget *b = gtk_button_new_with_label(cams[i].label.c_str());
		gtk_widget_add_css_class(b, "cam-pill");
		g_object_set_data(G_OBJECT(b), "cam-idx", GINT_TO_POINTER(static_cast<int>(i)));
		g_signal_connect(b, "clicked", G_CALLBACK(onSwitchCam), app);
		gtk_box_append(GTK_BOX(pillBox), b);
		app->camBtns.push_back(b);
	}

	if (torchAvailable()) {
		GtkWidget *torch = gtk_toggle_button_new();
		gtk_button_set_icon_name(GTK_BUTTON(torch), "flashlight-symbolic");
		g_signal_connect(torch, "toggled", G_CALLBACK(onToggleTorch), app);
		gtk_box_append(GTK_BOX(topBar), torch);
	}

	/* Viewfinder overlay stack */
	GtkWidget *overlay = gtk_overlay_new();
	gtk_widget_set_vexpand(overlay, TRUE);
	gtk_widget_set_hexpand(overlay, TRUE);
	gtk_box_append(GTK_BOX(root), overlay);

	app->glArea = gtk_gl_area_new();
	gtk_gl_area_set_use_es(GTK_GL_AREA(app->glArea), TRUE);
	gtk_gl_area_set_auto_render(GTK_GL_AREA(app->glArea), FALSE);
	gtk_widget_set_vexpand(app->glArea, TRUE);
	gtk_widget_set_hexpand(app->glArea, TRUE);
	g_signal_connect(app->glArea, "realize", G_CALLBACK(onGlRealize), app);
	g_signal_connect(app->glArea, "render", G_CALLBACK(onGlRender), app);
	gtk_overlay_set_child(GTK_OVERLAY(overlay), app->glArea);

	app->focusOverlay = gtk_drawing_area_new();
	gtk_widget_set_vexpand(app->focusOverlay, TRUE);
	gtk_widget_set_hexpand(app->focusOverlay, TRUE);
	gtk_drawing_area_set_draw_func(GTK_DRAWING_AREA(app->focusOverlay),
				       onFocusDraw, app, nullptr);
	GtkGesture *tap = gtk_gesture_click_new();
	g_signal_connect(tap, "pressed", G_CALLBACK(onTapFocus), app);
	gtk_widget_add_controller(app->focusOverlay, GTK_EVENT_CONTROLLER(tap));
	gtk_overlay_add_overlay(GTK_OVERLAY(overlay), app->focusOverlay);

	app->statusLabel = gtk_label_new("");
	gtk_widget_set_halign(app->statusLabel, GTK_ALIGN_CENTER);
	gtk_widget_set_valign(app->statusLabel, GTK_ALIGN_START);
	gtk_widget_set_margin_top(app->statusLabel, 8);
	gtk_widget_add_css_class(app->statusLabel, "overlay-bar");
	gtk_overlay_add_overlay(GTK_OVERLAY(overlay), app->statusLabel);

	/* Bottom controls */
	GtkWidget *bottom = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 24);
	gtk_widget_set_halign(bottom, GTK_ALIGN_FILL);
	gtk_widget_set_margin_start(bottom, 24);
	gtk_widget_set_margin_end(bottom, 24);
	gtk_widget_set_margin_top(bottom, 16);
	gtk_widget_set_margin_bottom(bottom, 20);
	gtk_box_append(GTK_BOX(root), bottom);

	GtkWidget *galleryBtn = gtk_button_new_from_icon_name("folder-pictures-symbolic");
	gtk_widget_set_hexpand(galleryBtn, TRUE);
	gtk_widget_set_halign(galleryBtn, GTK_ALIGN_START);
	gtk_widget_set_valign(galleryBtn, GTK_ALIGN_CENTER);
	g_signal_connect(galleryBtn, "clicked", G_CALLBACK(onOpenGallery), app);
	gtk_box_append(GTK_BOX(bottom), galleryBtn);

	app->shutterBtn = gtk_button_new();
	gtk_widget_add_css_class(app->shutterBtn, "shutter");
	gtk_widget_set_valign(app->shutterBtn, GTK_ALIGN_CENTER);
	g_signal_connect(app->shutterBtn, "clicked", G_CALLBACK(onShutter), app);
	gtk_box_append(GTK_BOX(bottom), app->shutterBtn);

	app->recordBtn = gtk_button_new_from_icon_name("media-record-symbolic");
	gtk_widget_add_css_class(app->recordBtn, "rec-btn");
	gtk_widget_set_valign(app->recordBtn, GTK_ALIGN_CENTER);
	gtk_widget_set_tooltip_text(app->recordBtn, "开始/停止硬件编码录像 (H.264)");
	g_signal_connect(app->recordBtn, "clicked", G_CALLBACK(onRecordToggle), app);
	gtk_box_append(GTK_BOX(bottom), app->recordBtn);

	GtkWidget *flipBtn = gtk_button_new_from_icon_name("camera-switch-symbolic");
	gtk_widget_set_hexpand(flipBtn, TRUE);
	gtk_widget_set_halign(flipBtn, GTK_ALIGN_END);
	gtk_widget_set_valign(flipBtn, GTK_ALIGN_CENTER);
	g_signal_connect(flipBtn, "clicked", G_CALLBACK(onFlipFrontRear), app);
	gtk_box_append(GTK_BOX(bottom), flipBtn);

	if (!cams.empty()) {
		app->engine->startViewfinder(0);
		updateCamButtons(app);
	} else {
		showToast(app, "未检测到摄像头");
	}

	g_timeout_add(33, onFrameTick, app);
	gtk_window_present(GTK_WINDOW(win));
}

void onSignal(int)
{
	setTorch(false);
	if (gApp && gApp->engine) {
		gApp->engine->stopRecording();
		gApp->engine->stop();
	}
	std::_Exit(0);
}

} // namespace

int main(int argc, char **argv)
{
	std::string testShot;
	std::string testVideo;
	std::string wantCam = "s5kgm1st";
	std::string codec = "h264";
	int videoSec = 3;
	for (int i = 1; i < argc; ++i) {
		std::string arg = argv[i];
		if (arg == "--test-shot" && i + 1 < argc)
			testShot = argv[++i];
		else if (arg == "--test-video" && i + 1 < argc)
			testVideo = argv[++i];
		else if (arg == "--camera" && i + 1 < argc)
			wantCam = argv[++i];
		else if (arg == "--codec" && i + 1 < argc)
			codec = argv[++i];
		else if (arg == "--duration" && i + 1 < argc)
			videoSec = std::max(1, std::atoi(argv[++i]));
	}

	AppState app;
	gApp = &app;
	std::signal(SIGINT, onSignal);
	std::signal(SIGTERM, onSignal);

	try {
		app.engine = std::make_unique<CameraEngine>();
	} catch (const std::exception &e) {
		std::cerr << e.what() << "\n";
		return 1;
	}

	if (!testShot.empty()) {
		const auto &cams = app.engine->cameras();
		int idx = -1;
		for (size_t i = 0; i < cams.size(); ++i) {
			if (cams[i].model == wantCam) {
				idx = static_cast<int>(i);
				break;
			}
		}
		if (idx < 0 && !cams.empty())
			idx = 0;
		if (idx < 0) {
			std::cerr << "No cameras found\n";
			return 2;
		}
		if (!app.engine->startViewfinder(idx)) {
			std::cerr << "Failed to start viewfinder\n";
			return 3;
		}
		std::this_thread::sleep_for(std::chrono::milliseconds(600));
		bool ok = app.engine->captureStill(testShot);
		std::cout << "test-shot camera=" << cams[idx].model
			  << " path=" << testShot << " ok=" << (ok ? 1 : 0) << "\n";
		return ok ? 0 : 4;
	}

	if (!testVideo.empty()) {
		const auto &cams = app.engine->cameras();
		int idx = -1;
		for (size_t i = 0; i < cams.size(); ++i) {
			if (cams[i].model == wantCam) {
				idx = static_cast<int>(i);
				break;
			}
		}
		if (idx < 0 && !cams.empty())
			idx = 0;
		if (idx < 0) {
			std::cerr << "No cameras found\n";
			return 2;
		}
		if (!app.engine->startViewfinder(idx)) {
			std::cerr << "Failed to start viewfinder\n";
			return 3;
		}
		std::this_thread::sleep_for(std::chrono::milliseconds(500));
		if (!app.engine->startRecording(testVideo, codec, 30, 4)) {
			std::cerr << "Failed to start recording\n";
			return 4;
		}
		std::this_thread::sleep_for(std::chrono::seconds(videoSec));
		bool ok = app.engine->stopRecording();
		app.engine->stop();
		std::cout << "test-video camera=" << cams[idx].model
			  << " codec=" << codec
			  << " frames=" << app.engine->recordedFrames()
			  << " path=" << testVideo << " ok=" << (ok ? 1 : 0) << "\n";
		return ok ? 0 : 5;
	}

	AdwApplication *adw = adw_application_new("org.mt6853.RmxCamera",
						  G_APPLICATION_DEFAULT_FLAGS);
	g_signal_connect(adw, "activate", G_CALLBACK(onActivate), &app);
	int rc = g_application_run(G_APPLICATION(adw), argc, argv);
	setTorch(false);
	app.engine->stopRecording();
	app.engine->stop();
	g_object_unref(adw);
	return rc;
}
