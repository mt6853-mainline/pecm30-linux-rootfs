// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>

/* Render a GLSL checkerboard through Panfrost and verify every output pixel. */
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <gbm.h>
#include <xf86drm.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define WIDTH 64
#define HEIGHT 64

static GLuint compile_shader(GLenum type, const char *source)
{
	GLuint shader = glCreateShader(type);
	GLint compiled = 0;
	char log[4096];

	glShaderSource(shader, 1, &source, NULL);
	glCompileShader(shader);
	glGetShaderiv(shader, GL_COMPILE_STATUS, &compiled);
	if (!compiled) {
		glGetShaderInfoLog(shader, sizeof(log), NULL, log);
		fprintf(stderr, "GLSL compilation failed: %s\n", log);
		glDeleteShader(shader);
		return 0;
	}
	return shader;
}

int main(int argc, char **argv)
{
	static const char vertex_source[] =
		"attribute vec2 position;\n"
		"void main() { gl_Position = vec4(position, 0.0, 1.0); }\n";
	static const char fragment_source[] =
		"precision mediump float;\n"
		"uniform float phase;\n"
		"void main() {\n"
		"  float c = mod(floor(gl_FragCoord.x / 8.0) +\n"
		"                floor(gl_FragCoord.y / 8.0), 2.0);\n"
		"  gl_FragColor = vec4(c, 1.0 - c, phase, 1.0);\n"
		"}\n";
	static const GLfloat vertices[] = { -1, -1, 3, -1, -1, 3 };
	static const EGLint attributes[] = {
		EGL_SURFACE_TYPE, 0, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT,
		EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8,
		EGL_ALPHA_SIZE, 8, EGL_NONE,
	};
	static const EGLint context_attributes[] = { EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE };
	unsigned char pixels[WIDTH * HEIGHT * 4];
	EGLDisplay display = EGL_NO_DISPLAY;
	EGLContext context = EGL_NO_CONTEXT;
	struct gbm_device *gbm = NULL;
	EGLConfig config;
	EGLint count, major, minor;
	GLuint vs = 0, fs = 0, program = 0, buffer = 0, texture = 0, framebuffer = 0;
	GLint linked = 0, phase;
	int fd = -1, result = 1;
	const char *renderer;
	char path[64];

	setvbuf(stdout, NULL, _IONBF, 0);
	if (argc > 2 || (argc == 2 && !strcmp(argv[1], "--help"))) {
		printf("Usage: %s [output.ppm]\n", argv[0]);
		return argc > 2 ? 2 : 0;
	}
	for (unsigned int i = 128; i < 136; i++) {
		drmVersionPtr version;

		snprintf(path, sizeof(path), "/dev/dri/renderD%u", i);
		fd = open(path, O_RDWR | O_CLOEXEC);
		if (fd < 0)
			continue;
		version = drmGetVersion(fd);
		if (version && !strcmp(version->name, "panfrost")) {
			drmFreeVersion(version);
			break;
		}
		drmFreeVersion(version);
		close(fd);
		fd = -1;
	}
	if (fd < 0) {
		fprintf(stderr, "No Panfrost render node\n");
		goto cleanup;
	}
	gbm = gbm_create_device(fd);
	if (!gbm)
		goto egl_failure;
	display = eglGetPlatformDisplay(EGL_PLATFORM_GBM_KHR, gbm, NULL);
	if (display == EGL_NO_DISPLAY || !eglInitialize(display, &major, &minor))
		goto egl_failure;
	printf("%s: EGL %d.%d vendor=%s\n", path, major, minor,
	       eglQueryString(display, EGL_VENDOR));
	if (!eglBindAPI(EGL_OPENGL_ES_API) ||
	    !eglChooseConfig(display, attributes, &config, 1, &count) || count != 1)
		goto egl_failure;
	context = eglCreateContext(display, config, EGL_NO_CONTEXT, context_attributes);
	if (context == EGL_NO_CONTEXT ||
	    !eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, context))
		goto egl_failure;
	renderer = (const char *)glGetString(GL_RENDERER);
	printf("GL_RENDERER=%s\nGL_VERSION=%s\n", renderer,
	       glGetString(GL_VERSION));
	if (!renderer || !strstr(renderer, "Mali-G57") || !strstr(renderer, "Panfrost")) {
		fprintf(stderr, "Expected the hardware Mali-G57 Panfrost renderer\n");
		goto cleanup;
	}
	vs = compile_shader(GL_VERTEX_SHADER, vertex_source);
	fs = compile_shader(GL_FRAGMENT_SHADER, fragment_source);
	if (!vs || !fs)
		goto cleanup;
	program = glCreateProgram();
	glAttachShader(program, vs);
	glAttachShader(program, fs);
	glBindAttribLocation(program, 0, "position");
	glLinkProgram(program);
	glGetProgramiv(program, GL_LINK_STATUS, &linked);
	if (!linked) {
		char log[4096];

		glGetProgramInfoLog(program, sizeof(log), NULL, log);
		fprintf(stderr, "GLSL link failed: %s\n", log);
		goto cleanup;
	}
	glUseProgram(program);
	phase = glGetUniformLocation(program, "phase");
	if (phase < 0)
		goto cleanup;
	glGenBuffers(1, &buffer);
	glBindBuffer(GL_ARRAY_BUFFER, buffer);
	glBufferData(GL_ARRAY_BUFFER, sizeof(vertices), vertices, GL_STATIC_DRAW);
	glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, NULL);
	glEnableVertexAttribArray(0);
	glGenTextures(1, &texture);
	glBindTexture(GL_TEXTURE_2D, texture);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
	glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, WIDTH, HEIGHT, 0, GL_RGBA,
		     GL_UNSIGNED_BYTE, NULL);
	glGenFramebuffers(1, &framebuffer);
	glBindFramebuffer(GL_FRAMEBUFFER, framebuffer);
	glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D,
			       texture, 0);
	if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE)
		goto cleanup;
	glViewport(0, 0, WIDTH, HEIGHT);
	glDisable(GL_DITHER);
	glPixelStorei(GL_PACK_ALIGNMENT, 1);
	for (unsigned int frame = 0; frame < 12; frame++) {
		unsigned int blue = frame % 3 == 0 ? 0 : frame % 3 == 1 ? 128 : 255;

		glUniform1f(phase, (frame % 3) / 2.0f);
		glDrawArrays(GL_TRIANGLES, 0, 3);
		glFinish();
		glReadPixels(0, 0, WIDTH, HEIGHT, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
		if (glGetError() != GL_NO_ERROR) {
			fprintf(stderr, "OpenGL ES error at frame %u\n", frame);
			goto cleanup;
		}
		for (unsigned int y = 0; y < HEIGHT; y++) {
			for (unsigned int x = 0; x < WIDTH; x++) {
				unsigned int c = ((x / 8) + (y / 8)) & 1;
				const unsigned char *p = pixels + (y * WIDTH + x) * 4;

				if (abs(p[0] - (int)(c * 255)) > 1 ||
				    abs(p[1] - (int)((1 - c) * 255)) > 1 ||
				    abs(p[2] - (int)blue) > 1 || p[3] != 255) {
					fprintf(stderr, "Pixel mismatch frame=%u xy=%u,%u RGBA=%u,%u,%u,%u\n",
						frame, x, y, p[0], p[1], p[2], p[3]);
					goto cleanup;
				}
			}
		}
		printf("frame %u: all %u shader pixels match\n", frame, WIDTH * HEIGHT);
		usleep(150000);
	}
	if (argc == 2) {
		FILE *output = fopen(argv[1], "wb");

		if (!output)
			goto cleanup;
		fprintf(output, "P6\n%u %u\n255\n", WIDTH, HEIGHT);
		for (unsigned int i = 0; i < WIDTH * HEIGHT; i++) {
			if (fwrite(pixels + i * 4, 1, 3, output) != 3) {
				fclose(output);
				goto cleanup;
			}
		}
		if (fclose(output))
			goto cleanup;
	}
	puts("PASS: 12 hardware GLSL checkerboard frames, 49152 verified pixels");
	result = 0;
	goto cleanup;
egl_failure:
	fprintf(stderr, "EGL/GBM initialization failed: 0x%x\n", eglGetError());
cleanup:
	if (context != EGL_NO_CONTEXT) {
		glDeleteFramebuffers(1, &framebuffer);
		glDeleteTextures(1, &texture);
		glDeleteBuffers(1, &buffer);
		glDeleteProgram(program);
		glDeleteShader(vs);
		glDeleteShader(fs);
		eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
		eglDestroyContext(display, context);
	}
	if (display != EGL_NO_DISPLAY)
		eglTerminate(display);
	if (gbm)
		gbm_device_destroy(gbm);
	if (fd >= 0)
		close(fd);
	return result;
}
