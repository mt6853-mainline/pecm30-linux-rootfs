#include <algorithm>
#include <array>
#include <cerrno>
#include <chrono>
#include <condition_variable>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <system_error>

#include <fcntl.h>
#include <linux/dma-buf.h>
#include <linux/videodev2.h>
#include <poll.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#include <libcamera/libcamera.h>
extern "C" {
#include <libavformat/avformat.h>
}

using namespace libcamera;
using namespace std::chrono;

namespace {
constexpr unsigned int width = 1920, height = 1080, pixels = width * height;
constexpr unsigned int depth = 3, gop = 30;
constexpr auto input = V4L2_BUF_TYPE_VIDEO_OUTPUT;
constexpr auto output = V4L2_BUF_TYPE_VIDEO_CAPTURE;
constexpr AVRational timeBase{ 1, 1000000 };
volatile sig_atomic_t interrupted;

void require(bool ok, const char *message)
{
	if (!ok)
		throw std::runtime_error(message);
}

void command(int fd, unsigned long op, void *arg)
{
	while (ioctl(fd, op, arg)) {
		if (errno != EINTR)
			throw std::system_error(errno, std::generic_category(), "ioctl " + std::to_string(op));
	}
}

struct Mapping {
	uint8_t *base = nullptr;
	size_t length = 0;

	Mapping() = default;
	Mapping(const Mapping &) = delete;
	~Mapping()
	{
		if (base)
			munmap(base, length);
	}

	void map(int fd, size_t size, off_t offset, int prot)
	{
		void *addr = mmap(nullptr, size, prot, MAP_SHARED, fd, offset);
		if (addr == MAP_FAILED)
			throw std::system_error(errno, std::generic_category(), "mmap");
		base = static_cast<uint8_t *>(addr);
		length = size;
	}
};

struct CameraFrame {
	std::unique_ptr<Request> request;
	std::array<Mapping, 2> maps;

	void copy(uint8_t *dest)
	{
		auto *buffer = request->buffers().begin()->second;
		auto planes = buffer->planes();
		const auto &meta = buffer->metadata();
		require(meta.status == FrameMetadata::FrameSuccess && planes.size() == 2 &&
			meta.planes().size() == 2, "bad camera frame");
		for (unsigned int plane = 0; plane < planes.size(); plane++) {
			auto &part = planes[plane];
			size_t bytes = pixels >> plane;
			require(meta.planes()[plane].bytesused == bytes && part.length >= bytes &&
				part.offset != FrameBuffer::Plane::kInvalidOffset, "bad NV12 plane");
			if (!maps[plane].base)
				maps[plane].map(part.fd.get(), size_t(part.offset) + bytes, 0, PROT_READ);
			dma_buf_sync sync{ DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ };
			command(part.fd.get(), DMA_BUF_IOCTL_SYNC, &sync);
			memcpy(dest, maps[plane].base + part.offset, bytes);
			sync.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ;
			command(part.fd.get(), DMA_BUF_IOCTL_SYNC, &sync);
			dest += bytes;
		}
	}
};

struct Capture {
	std::shared_ptr<Camera> camera;
	std::unique_ptr<CameraConfiguration> config;
	std::unique_ptr<FrameBufferAllocator> allocator;
	std::deque<CameraFrame> frames;
	std::mutex mutex;
	std::condition_variable ready;
	std::deque<Request *> completed;
	bool running = false;

	~Capture()
	{
		if (!camera)
			return;
		stop();
		camera->requestCompleted.disconnect(this);
		frames.clear();
		allocator.reset();
		camera->release();
	}

	void complete(Request *request)
	{
		std::lock_guard guard(mutex);
		completed.push_back(request);
		ready.notify_one();
	}

	void start(CameraManager &manager)
	{
		for (const auto &candidate : manager.cameras()) {
			if (candidate->properties().get(properties::Model) == "ov16a10") {
				require(!candidate->acquire(), "main camera busy");
				camera = candidate;
				break;
			}
		}
		require(bool(camera), "OV16A10 not found");
		config = camera->generateConfiguration({ StreamRole::VideoRecording });
		require(config && config->size() == 1 && config->validate() == CameraConfiguration::Valid,
			"no video configuration");
		auto &stream = config->at(0);
		fprintf(stderr, "camera=%s %s stride=%u buffers=%u\n", stream.toString().c_str(),
			ColorSpace::toString(stream.colorSpace).c_str(), stream.stride, stream.bufferCount);
		require(stream.size == Size(width, height) && stream.pixelFormat == formats::NV12 &&
			stream.stride == width && stream.colorSpace == ColorSpace::Sycc,
			"need ISP5 1080p NV12/sYCC video configuration");
		require(!camera->configure(config.get()), "camera configure failed");
		allocator = std::make_unique<FrameBufferAllocator>(camera);
		require(allocator->allocate(stream.stream()) >= 2, "camera buffer allocation failed");
		for (const auto &buffer : allocator->buffers(stream.stream())) {
			auto &slot = frames.emplace_back();
			slot.request = camera->createRequest(frames.size() - 1);
			require(slot.request && !slot.request->addBuffer(stream.stream(), buffer.get()),
				"camera request failed");
		}
		camera->requestCompleted.connect(this, &Capture::complete);
		require(!camera->start(), "camera start failed");
		running = true;
		for (auto &slot : frames)
			require(!camera->queueRequest(slot.request.get()), "camera queue failed");
	}

	CameraFrame &next()
	{
		std::unique_lock guard(mutex);
		require(ready.wait_for(guard, seconds(3), [this] { return !completed.empty(); }),
			"camera timeout");
		auto *request = completed.front();
		completed.pop_front();
		require(request->status() == Request::RequestComplete, "camera cancelled");
		return frames.at(request->cookie());
	}

	void stop()
	{
		if (running) {
			camera->stop();
			running = false;
		}
	}
};

struct Movie {
	AVFormatContext *mux = nullptr;
	AVStream *video = nullptr;
	AVPacket *packet = nullptr;

	~Movie()
	{
		av_packet_free(&packet);
		if (mux) {
			avio_closep(&mux->pb);
			avformat_free_context(mux);
		}
	}

	void start(uint8_t *data, unsigned int bytes)
	{
		const uint8_t idr[] = { 0, 0, 0, 1, 0x65 };
		auto *slice = std::search(data, data + bytes, std::begin(idr), std::end(idr));
		require(slice != data + bytes && slice - data >= 12 && data[4] == 0x67,
			"missing Annex B headers");
		require(avformat_alloc_output_context2(&mux, nullptr, "mp4", nullptr) >= 0,
			"MP4 muxer unavailable");
		video = avformat_new_stream(mux, nullptr);
		packet = av_packet_alloc();
		require(video && packet, "MP4 allocation failed");
		video->time_base = timeBase;
		video->avg_frame_rate = { 30, 1 };
		auto *params = video->codecpar;
		params->codec_type = AVMEDIA_TYPE_VIDEO;
		params->codec_id = AV_CODEC_ID_H264;
		params->width = width;
		params->height = height;
		params->color_range = AVCOL_RANGE_JPEG;
		params->color_primaries = AVCOL_PRI_BT709;
		params->color_trc = AVCOL_TRC_IEC61966_2_1;
		params->color_space = AVCOL_SPC_SMPTE170M;
		params->extradata_size = slice - data;
		params->extradata = static_cast<uint8_t *>(av_mallocz(params->extradata_size +
								    AV_INPUT_BUFFER_PADDING_SIZE));
		require(params->extradata, "header allocation failed");
		memcpy(params->extradata, data, params->extradata_size);
		AVDictionary *options = nullptr;
		av_dict_set_int(&options, "fd", STDOUT_FILENO, 0);
		int result = avio_open2(&mux->pb, "fd:", AVIO_FLAG_WRITE, nullptr, &options);
		av_dict_free(&options);
		require(result >= 0 && avformat_write_header(mux, nullptr) >= 0, "MP4 header failed");
	}

	void write(uint8_t *data, unsigned int bytes, int64_t pts, bool key)
	{
		if (!mux)
			start(data, bytes);
		packet->data = data;
		packet->size = bytes;
		packet->pts = packet->dts = pts;
		packet->duration = 33333;
		packet->flags = key ? AV_PKT_FLAG_KEY : 0;
		av_packet_rescale_ts(packet, timeBase, video->time_base);
		require(av_write_frame(mux, packet) >= 0, "MP4 packet failed");
		av_packet_unref(packet);
	}
};

v4l2_buffer bufferFor(v4l2_buf_type type, unsigned int index = 0)
{
	v4l2_buffer buffer{};
	buffer.type = type;
	buffer.memory = V4L2_MEMORY_MMAP;
	buffer.index = index;
	return buffer;
}

struct Encoder {
	std::array<Mapping, depth> source, dest;
	std::array<int64_t, depth> timestamps{};
	unsigned int queued = 0, written = 0;
	Movie movie;

	void setup(v4l2_buf_type type, uint32_t fourcc)
	{
		v4l2_format fmt{};
		fmt.type = type;
		auto &pix = fmt.fmt.pix;
		pix.width = width;
		pix.height = height;
		pix.pixelformat = fourcc;
		pix.colorspace = V4L2_COLORSPACE_SRGB;
		pix.quantization = V4L2_QUANTIZATION_FULL_RANGE;
		command(STDIN_FILENO, VIDIOC_S_FMT, &fmt);
		require(pix.width == width && pix.height == height && pix.pixelformat == fourcc &&
			(type != input || (pix.bytesperline == width && pix.sizeimage == pixels * 3 / 2)),
			"bad encoder format");
	}

	void allocate(v4l2_buf_type type)
	{
		v4l2_requestbuffers request{};
		request.type = type;
		request.count = depth;
		request.memory = V4L2_MEMORY_MMAP;
		command(STDIN_FILENO, VIDIOC_REQBUFS, &request);
		require(request.count == depth, "bad encoder buffer count");
		for (unsigned int index = 0; index < depth; index++) {
			auto buffer = bufferFor(type, index);
			command(STDIN_FILENO, VIDIOC_QUERYBUF, &buffer);
			auto &mapping = type == input ? source[index] : dest[index];
			mapping.map(STDIN_FILENO, buffer.length, buffer.m.offset, PROT_READ | PROT_WRITE);
			if (type == output)
				command(STDIN_FILENO, VIDIOC_QBUF, &buffer);
		}
	}

	void init()
	{
		v4l2_capability cap{};
		command(STDIN_FILENO, VIDIOC_QUERYCAP, &cap);
		require(!strcmp(reinterpret_cast<char *>(cap.driver), "mt6853-venc"), "wrong encoder");
		setup(input, V4L2_PIX_FMT_NV12);
		setup(output, V4L2_PIX_FMT_H264);
		v4l2_control control{ V4L2_CID_MPEG_VIDEO_GOP_SIZE, gop };
		command(STDIN_FILENO, VIDIOC_S_CTRL, &control);
		allocate(input);
		allocate(output);
	}

	void stream(unsigned long op)
	{
		for (auto type : { input, output })
			command(STDIN_FILENO, op, &type);
	}

	void queue(int64_t pts)
	{
		auto buffer = bufferFor(input, queued % depth);
		timestamps[buffer.index] = pts;
		buffer.timestamp.tv_sec = pts / 1000000;
		buffer.timestamp.tv_usec = pts % 1000000;
		buffer.bytesused = pixels * 3 / 2;
		command(STDIN_FILENO, VIDIOC_QBUF, &buffer);
		if (!queued)
			stream(VIDIOC_STREAMON);
		queued++;
	}

	void receive()
	{
		pollfd event{ STDIN_FILENO, POLLIN, 0 };
		int result;
		do {
			result = poll(&event, 1, 3000);
		} while (result < 0 && errno == EINTR);
		require(result == 1 && (event.revents & POLLIN), "encoder timeout");
		auto src = bufferFor(input), dst = bufferFor(output);
		command(STDIN_FILENO, VIDIOC_DQBUF, &dst);
		command(STDIN_FILENO, VIDIOC_DQBUF, &src);
		bool key = dst.flags & V4L2_BUF_FLAG_KEYFRAME;
		int64_t pts = dst.timestamp.tv_sec * 1000000LL + dst.timestamp.tv_usec;
		require(!((src.flags | dst.flags) & V4L2_BUF_FLAG_ERROR) &&
			src.index == written % depth && dst.index < depth &&
			src.sequence == written && dst.sequence == written && key == !(written % gop) &&
			dst.bytesused && dst.bytesused <= dest[dst.index].length &&
			pts == timestamps[src.index], "invalid encoded frame");
		movie.write(dest[dst.index].base, dst.bytesused, pts, key);
		written++;
		dst = bufferFor(output, dst.index);
		command(STDIN_FILENO, VIDIOC_QBUF, &dst);
	}
};

void record(CameraManager &manager, unsigned int limit)
{
	Encoder encoder;
	Capture capture;
	int64_t first = 0, last = 0, maxGap = 0, copyUs = 0;
	unsigned int gaps = 0;
	encoder.init();
	capture.start(manager);
	while (!interrupted && encoder.queued < limit) {
		auto &frame = capture.next();
		auto stamp = frame.request->metadata().get(controls::SensorTimestamp);
		require(stamp && *stamp > last, "missing or nonmonotonic sensor timestamp");
		if (!first)
			first = *stamp;
		else {
			maxGap = std::max(maxGap, *stamp - last);
			gaps += *stamp - last > 50000000;
		}
		last = *stamp;
		auto begin = steady_clock::now();
		frame.copy(encoder.source[encoder.queued % depth].base);
		copyUs += duration_cast<microseconds>(steady_clock::now() - begin).count();
		encoder.queue((last - first) / 1000);
		frame.request->reuse(Request::ReuseBuffers);
		require(!capture.camera->queueRequest(frame.request.get()), "camera requeue failed");
		if (encoder.queued - encoder.written == depth)
			encoder.receive();
	}
	capture.stop();
	require(encoder.queued, "no frames");
	while (encoder.written < encoder.queued)
		encoder.receive();
	encoder.stream(VIDIOC_STREAMOFF);
	require(av_write_trailer(encoder.movie.mux) >= 0 &&
		avio_closep(&encoder.movie.mux->pb) >= 0, "MP4 finalization failed");
	fprintf(stderr, "frames=%u fps=%.3f gaps=%u max_ms=%.3f copy_ms=%.3f\n",
		encoder.written, last == first ? 0.0 : (encoder.written - 1) * 1e9 / (last - first),
		gaps, maxGap / 1e6, copyUs / 1e3 / encoder.written);
}
}

int main(int argc, char **argv)
{
	char *end = nullptr;
	long count = argc == 2 ? strtol(argv[1], &end, 10) : 0;
	struct stat status{};
	if (!end || count < 1 || count > 108000 || *end || fstat(STDOUT_FILENO, &status) ||
	    !S_ISREG(status.st_mode) || status.st_size != 0) {
		fprintf(stderr, "Usage: pecm30-record FRAMES <>/dev/videoN >new.mp4\n");
		return 2;
	}
	std::signal(SIGINT, [](int) { interrupted = 1; });
	std::signal(SIGTERM, [](int) { interrupted = 1; });
	try {
		CameraManager manager;
		require(!manager.start(), "libcamera start failed");
		record(manager, count);
		manager.stop();
		return 0;
	} catch (const std::exception &error) {
		fprintf(stderr, "pecm30-record: %s\n", error.what());
		return 1;
	}
}
