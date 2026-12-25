CXX ?= g++
CXXFLAGS ?= -O2 -std=c++17 -Wall -Wextra
PKG_DEPS = gtk4 libadwaita-1 libcamera epoxy libjpeg

CFLAGS_DEP := $(shell pkg-config --cflags $(PKG_DEPS))
LIBS_DEP   := $(shell pkg-config --libs $(PKG_DEPS))

all: rmx-camera

rmx-camera: rmx-camera.cpp
	$(CXX) $(CXXFLAGS) $(CFLAGS_DEP) -o $@ $< $(LIBS_DEP) -lpthread

install: rmx-camera
	install -Dm755 rmx-camera /usr/local/bin/rmx-camera
	install -Dm644 rmx-camera.desktop /usr/share/applications/rmx-camera.desktop

clean:
	rm -f rmx-camera

.PHONY: all install clean
