// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>

/* Render into a native DRM DMA buffer through Panfrost, then scan it out. */
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <GLES2/gl2ext.h>
#include <drm_fourcc.h>
#include <xf86drm.h>
#include <xf86drmMode.h>
#include <gbm.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

static volatile sig_atomic_t stopped;

static void stop(int signal_number)
{
	(void)signal_number;
	stopped = 1;
}

static GLuint shader(GLenum type, const char *source)
{
	GLuint id = glCreateShader(type);
	GLint ok = 0;
	char log[2048];

	glShaderSource(id, 1, &source, NULL);
	glCompileShader(id);
	glGetShaderiv(id, GL_COMPILE_STATUS, &ok);
	if (!ok) {
		glGetShaderInfoLog(id, sizeof(log), NULL, log);
		fprintf(stderr, "shader: %s\n", log);
		glDeleteShader(id);
		return 0;
	}
	return id;
}

static bool driver_is(int fd, const char *name)
{
	drmVersionPtr version = drmGetVersion(fd);
	bool matches = version && !strcmp(version->name, name);

	drmFreeVersion(version);
	return matches;
}

int main(int argc, char **argv)
{
	static const char vertex[] =
		"attribute vec2 position;\n"
		"void main(){gl_Position=vec4(position,0.0,1.0);}\n";
	static const char fragment[] =
		"precision highp float;\n"
		"uniform float phase;\n"
		"void main(){\n"
		" float x=gl_FragCoord.x, y=gl_FragCoord.y;\n"
		" float c=mod(floor(x/64.0)+floor(y/64.0),2.0);\n"
		" vec3 color=vec3(c,1.0-c,phase);\n"
		" if(y>=1200.0){\n"
		"  float bar=floor(x/180.0);\n"
		"  if(bar<1.0)color=vec3(1,0,0);\n"
		"  else if(bar<2.0)color=vec3(0,1,0);\n"
		"  else if(bar<3.0)color=vec3(0,0,1);\n"
		"  else if(bar<4.0)color=vec3(1);\n"
		"  else if(bar<5.0)color=vec3(0.5);\n"
		"  else color=vec3(0);\n"
		" }\n"
		" gl_FragColor=vec4(color,1.0);\n"
		"}\n";
	static const GLfloat triangle[] = {-1, -1, 3, -1, -1, 3};
	static const EGLint config_attrs[] = {
		EGL_SURFACE_TYPE, 0, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT,
		EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_NONE,
	};
	static const EGLint context_attrs[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
	static const unsigned char colors[][3] = {
		{255, 0, 0}, {0, 255, 0}, {0, 0, 255},
		{255, 255, 255}, {128, 128, 128}, {0, 0, 0},
	};
	drmModeRes *resources = NULL;
	drmModeConnector *connector = NULL;
	drmModeCrtc *saved = NULL;
	drmModeModeInfo mode = {0};
	/* Mali-G57 requires a 64-byte linear stride: pad storage, not the mode. */
	struct drm_mode_create_dumb dumb = {.width = 1088, .height = 2400, .bpp = 32};
	struct gbm_device *gbm = NULL;
	EGLDisplay display = EGL_NO_DISPLAY;
	EGLContext context = EGL_NO_CONTEXT;
	EGLImageKHR image = EGL_NO_IMAGE_KHR;
	PFNEGLCREATEIMAGEKHRPROC create_image = NULL;
	PFNEGLDESTROYIMAGEKHRPROC destroy_image = NULL;
	PFNGLEGLIMAGETARGETRENDERBUFFERSTORAGEOESPROC image_storage = NULL;
	GLuint vs = 0, fs = 0, program = 0, vbo = 0, rb = 0, fbo = 0;
	uint32_t fb = 0, connector_id = 0;
	unsigned char *pixels = NULL;
	int kms = -1, gpu = -1, prime = -1, ret = 1;
	EGLint count, major, minor;
	EGLConfig config;
	GLint linked = 0, phase;
	bool changed = false;
	long seconds = 1200;
	int nominal = 60;
	const char *stage = "native DRM setup";
	char path[64], *end;

	setvbuf(stdout, NULL, _IONBF, 0);
	if (argc > 3 || (argc == 2 && !strcmp(argv[1], "--help"))) {
		printf("Usage: %s [60|90] [hold-seconds:1..1800]\n", argv[0]);
		return argc > 3 ? 2 : 0;
	}
	if (argc > 1) {
		if (strcmp(argv[1], "60") && strcmp(argv[1], "90"))
			return 2;
		nominal = atoi(argv[1]);
	}
	if (argc > 2) {
		errno = 0;
		seconds = strtol(argv[2], &end, 10);
		if (errno || *end || seconds < 1 || seconds > 1800)
			return 2;
	}
	signal(SIGTERM, stop);
	signal(SIGINT, stop);
	kms = open("/dev/dri/card0", O_RDWR | O_CLOEXEC);
	if (kms < 0 || !driver_is(kms, "mediatek") || drmSetMaster(kms))
		goto cleanup;
	resources = drmModeGetResources(kms);
	if (!resources)
		goto cleanup;
	for (int i = 0; i < resources->count_connectors; i++) {
		connector = drmModeGetConnector(kms, resources->connectors[i]);
		if (connector && connector->connection == DRM_MODE_CONNECTED &&
		    connector->connector_type == DRM_MODE_CONNECTOR_DSI)
			break;
		drmModeFreeConnector(connector);
		connector = NULL;
	}
	if (!connector)
		goto cleanup;
	connector_id = connector->connector_id;
	for (int i = 0; i < connector->count_modes; i++) {
		drmModeModeInfo *candidate = &connector->modes[i];

		if (candidate->hdisplay == 1080 && candidate->vdisplay == 2400 &&
		    candidate->vtotal == (nominal == 60 ? 3695 : 2468))
			mode = *candidate;
	}
	if (!mode.clock)
		goto cleanup;
	drmModeEncoder *encoder = drmModeGetEncoder(kms, connector->encoder_id);
	if (!encoder)
		goto cleanup;
	saved = drmModeGetCrtc(kms, encoder->crtc_id);
	drmModeFreeEncoder(encoder);
	if (!saved || !saved->mode_valid)
		goto cleanup;
	for (unsigned i = 128; i < 136; i++) {
		snprintf(path, sizeof(path), "/dev/dri/renderD%u", i);
		gpu = open(path, O_RDWR | O_CLOEXEC);
		if (gpu >= 0 && driver_is(gpu, "panfrost"))
			break;
		if (gpu >= 0)
			close(gpu);
		gpu = -1;
	}
	if (gpu < 0)
		goto cleanup;
	stage = "Panfrost EGL context";
	gbm = gbm_create_device(gpu);
	if (!gbm)
		goto cleanup;
	display = eglGetPlatformDisplay(EGL_PLATFORM_GBM_KHR, gbm, NULL);
	if (display == EGL_NO_DISPLAY || !eglInitialize(display, &major, &minor) ||
	    !eglBindAPI(EGL_OPENGL_ES_API) ||
	    !eglChooseConfig(display, config_attrs, &config, 1, &count) || count != 1)
		goto cleanup;
	context = eglCreateContext(display, config, EGL_NO_CONTEXT, context_attrs);
	if (context == EGL_NO_CONTEXT ||
	    !eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, context))
		goto cleanup;
	const char *renderer = (const char *)glGetString(GL_RENDERER);
	printf("GL_RENDERER=%s\n", renderer ? renderer : "(null)");
	if (!renderer || !strstr(renderer, "Mali-G57") || !strstr(renderer, "Panfrost"))
		goto cleanup;
	create_image = (PFNEGLCREATEIMAGEKHRPROC)eglGetProcAddress("eglCreateImageKHR");
	destroy_image = (PFNEGLDESTROYIMAGEKHRPROC)eglGetProcAddress("eglDestroyImageKHR");
	image_storage = (PFNGLEGLIMAGETARGETRENDERBUFFERSTORAGEOESPROC)
		eglGetProcAddress("glEGLImageTargetRenderbufferStorageOES");
	if (!create_image || !destroy_image || !image_storage)
		goto cleanup;
	/* The display has no IOMMU mapping yet: allocate its contiguous DMA BO. */
	stage = "native DMA buffer allocation/export";
	if (ioctl(kms, DRM_IOCTL_MODE_CREATE_DUMB, &dumb) ||
	    drmPrimeHandleToFD(kms, dumb.handle, DRM_CLOEXEC | DRM_RDWR, &prime))
		goto cleanup;
	printf("native DMA-BUF allocation: storage=%ux%u visible=1080x2400 pitch=%u size=%llu\n",
	       dumb.width, dumb.height, dumb.pitch, (unsigned long long)dumb.size);
	if ((dumb.pitch & 63) || dumb.pitch < 1080 * 4 ||
	    dumb.size < (uint64_t)dumb.pitch * 2400) {
		fprintf(stderr, "native DMA-BUF does not meet Panfrost stride/size requirements\n");
		goto cleanup;
	}
	const EGLint image_attrs[] = {
		EGL_WIDTH, 1080, EGL_HEIGHT, 2400,
		EGL_LINUX_DRM_FOURCC_EXT, DRM_FORMAT_XRGB8888,
		EGL_DMA_BUF_PLANE0_FD_EXT, prime,
		EGL_DMA_BUF_PLANE0_PITCH_EXT, (EGLint)dumb.pitch,
		EGL_DMA_BUF_PLANE0_OFFSET_EXT, 0, EGL_NONE,
	};
	stage = "EGL DMA-BUF import";
	image = create_image(display, EGL_NO_CONTEXT, EGL_LINUX_DMA_BUF_EXT,
			     NULL, image_attrs);
	if (image == EGL_NO_IMAGE_KHR)
		goto cleanup;
	stage = "DMA-BUF renderbuffer attachment";
	glGenRenderbuffers(1, &rb);
	glBindRenderbuffer(GL_RENDERBUFFER, rb);
	image_storage(GL_RENDERBUFFER, image);
	glGenFramebuffers(1, &fbo);
	glBindFramebuffer(GL_FRAMEBUFFER, fbo);
	glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, rb);
	if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE)
		goto cleanup;
	printf("native DMA-BUF imported into Panfrost: 1080x2400 XRGB8888 pitch=%u\n", dumb.pitch);
	stage = "scanout shader compilation";
	vs = shader(GL_VERTEX_SHADER, vertex);
	fs = shader(GL_FRAGMENT_SHADER, fragment);
	if (!vs || !fs)
		goto cleanup;
	program = glCreateProgram();
	glAttachShader(program, vs);
	glAttachShader(program, fs);
	glBindAttribLocation(program, 0, "position");
	glLinkProgram(program);
	glGetProgramiv(program, GL_LINK_STATUS, &linked);
	if (!linked)
		goto cleanup;
	glUseProgram(program);
	phase = glGetUniformLocation(program, "phase");
	if (phase < 0)
		goto cleanup;
	glGenBuffers(1, &vbo);
	glBindBuffer(GL_ARRAY_BUFFER, vbo);
	glBufferData(GL_ARRAY_BUFFER, sizeof(triangle), triangle, GL_STATIC_DRAW);
	glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, NULL);
	glEnableVertexAttribArray(0);
	glViewport(0, 0, 1080, 2400);
	glDisable(GL_DITHER);
	glPixelStorei(GL_PACK_ALIGNMENT, 1);
	pixels = malloc(1080 * 2400 * 4);
	if (!pixels)
		goto cleanup;
	stage = "GPU DMA-BUF pixel verification";
	for (unsigned frame = 0; frame < 3; frame++) {
		unsigned blue = frame == 0 ? 0 : frame == 1 ? 128 : 255;

		glUniform1f(phase, frame / 2.0f);
		glDrawArrays(GL_TRIANGLES, 0, 3);
		glFinish();
		glReadPixels(0, 0, 1080, 2400, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
		if (glGetError() != GL_NO_ERROR)
			goto cleanup;
		for (unsigned y = 0; y < 2400; y++) {
			for (unsigned x = 0; x < 1080; x++) {
				unsigned c = ((x / 64) + (y / 64)) & 1;
				unsigned expected[3] = {c * 255, (1 - c) * 255, blue};
				unsigned char *actual = pixels + (y * 1080 + x) * 4;

				if (y >= 1200)
					for (unsigned channel = 0; channel < 3; channel++)
						expected[channel] = colors[x / 180][channel];
				for (unsigned channel = 0; channel < 4; channel++) {
					unsigned value = channel == 3 ? 255 : expected[channel];

					if ((channel == 3 && actual[channel] != 255) ||
					    abs((int)actual[channel] - (int)value) > 1) {
						fprintf(stderr, "scanout pixel mismatch frame=%u xy=%u,%u channel=%u actual=%u expected=%u\n",
							frame, x, y, channel, actual[channel], value);
						goto cleanup;
					}
				}
			}
		}
		printf("GPU DMA-BUF frame %u: 2592000 pixels match\n", frame);
		usleep(150000);
	}
	uint32_t handles[4] = {dumb.handle}, strides[4] = {dumb.pitch}, offsets[4] = {0};
	stage = "native DRM scanout";
	if (drmModeAddFB2(kms, 1080, 2400, DRM_FORMAT_XRGB8888,
			 handles, strides, offsets, &fb, 0) ||
	    drmModeSetCrtc(kms, saved->crtc_id, fb, 0, 0, &connector_id, 1, &mode))
		goto cleanup;
	changed = true;
	printf("PASS: GPU-rendered DMA-BUF is on native DRM at nominal %d Hz; holding %ld seconds\n",
	       nominal, seconds);
	for (long second = 0; second < seconds && !stopped; second++)
		sleep(1);
	ret = 0;
cleanup:
	if (ret)
		fprintf(stderr, "GPU scanout failed at %s: errno=%d (%s), EGL=0x%x\n",
			stage, errno, strerror(errno), eglGetError());
	if (changed && drmModeSetCrtc(kms, saved->crtc_id, saved->buffer_id,
				      saved->x, saved->y, &connector_id, 1, &saved->mode)) {
		perror("restore native DRM scanout");
		ret = 1;
	} else if (changed) {
		puts("restored original native DRM scanout");
	}
	if (context != EGL_NO_CONTEXT) {
		glDeleteFramebuffers(1, &fbo);
		glDeleteRenderbuffers(1, &rb);
		glDeleteBuffers(1, &vbo);
		glDeleteProgram(program);
		glDeleteShader(vs);
		glDeleteShader(fs);
	}
	if (image != EGL_NO_IMAGE_KHR)
		destroy_image(display, image);
	if (context != EGL_NO_CONTEXT) {
		eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
		eglDestroyContext(display, context);
	}
	if (display != EGL_NO_DISPLAY)
		eglTerminate(display);
	if (gbm)
		gbm_device_destroy(gbm);
	if (gpu >= 0)
		close(gpu);
	if (prime >= 0)
		close(prime);
	if (fb)
		drmModeRmFB(kms, fb);
	if (dumb.handle) {
		struct drm_mode_destroy_dumb destroy = {.handle = dumb.handle};

		ioctl(kms, DRM_IOCTL_MODE_DESTROY_DUMB, &destroy);
	}
	drmModeFreeCrtc(saved);
	drmModeFreeConnector(connector);
	drmModeFreeResources(resources);
	if (kms >= 0)
		close(kms);
	free(pixels);
	return ret;
}
