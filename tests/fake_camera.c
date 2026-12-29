/* A USB webcam for the tests, loaded before the C library: /tmp/.../video7 is a file that behaves like a camera.
   It uses the header of the kernel, so a wrong structure in camera_worker.py is found here. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/select.h>
#include <time.h>
#include <unistd.h>
#include <linux/videodev2.h>

#define SLOT (1280 * 720 * 2)
static int cam = -1, on, queued[4], next, number, raw, width = 640, height = 480, fps = 30;
static FILE *note(void) { static FILE *f; if (!f) f = fopen(getenv("FAKE_CAMERA_LOG"), "a"); return f; }
#define SAY(...) do { fprintf(note(), __VA_ARGS__); fflush(note()); } while (0)
static int fail(int e) { errno = e; return -1; }

int ioctl(int fd, unsigned long req, ...) {
  va_list ap; va_start(ap, req); void *p = va_arg(ap, void *); va_end(ap);
  char path[64], name[256] = "";
  snprintf(path, sizeof path, "/proc/self/fd/%d", fd);
  ssize_t n = readlink(path, name, sizeof name - 1);
  if (n < 0 || !strstr(name, "/video")) return ((int (*)(int, unsigned long, void *))dlsym(RTLD_NEXT, "ioctl"))(fd, req, p);
  cam = fd; raw = strstr(name, "/video8") != NULL;
  switch (req) {
    case VIDIOC_QUERYCAP: {
      struct v4l2_capability *c = p; memset(c, 0, sizeof *c);
      strcpy((char *)c->card, raw ? "Old Cam" : "HD Webcam C270"); strcpy((char *)c->bus_info, strstr(name, "/video9") ? "platform:codec" : "usb-0000:01:00.0-1.2");
      c->capabilities = V4L2_CAP_VIDEO_CAPTURE | V4L2_CAP_META_CAPTURE | V4L2_CAP_STREAMING | V4L2_CAP_DEVICE_CAPS;
      c->device_caps = V4L2_CAP_STREAMING | (strstr(name, "/video6") ? V4L2_CAP_META_CAPTURE : V4L2_CAP_VIDEO_CAPTURE);
      return 0; }
    case VIDIOC_ENUM_FMT: {
      struct v4l2_fmtdesc *f = p;
      if (f->type != V4L2_BUF_TYPE_VIDEO_CAPTURE || f->index > (raw ? 0u : 1u)) return fail(EINVAL);
      f->pixelformat = f->index == 0 ? V4L2_PIX_FMT_YUYV : V4L2_PIX_FMT_MJPEG; return 0; }
    case VIDIOC_ENUM_FRAMESIZES: {
      static const int sizes[][2] = {{640, 480}, {160, 90}, {320, 240}, {1280, 720}, {4096, 2160}};
      struct v4l2_frmsizeenum *f = p;
      if (f->index > 4) return fail(EINVAL);
      f->type = V4L2_FRMSIZE_TYPE_DISCRETE; f->discrete.width = sizes[f->index][0]; f->discrete.height = sizes[f->index][1]; return 0; }
    case VIDIOC_S_FMT: {
      struct v4l2_format *f = p;
      width = f->fmt.pix.width; height = f->fmt.pix.height;
      SAY("fmt %dx%d %s\n", width, height, f->fmt.pix.pixelformat == V4L2_PIX_FMT_MJPEG ? "MJPG" : "YUYV"); return 0; }
    case VIDIOC_S_PARM: { struct v4l2_streamparm *s = p; SAY("fps %u/%u\n", s->parm.capture.timeperframe.denominator, s->parm.capture.timeperframe.numerator); return 0; }
    case VIDIOC_REQBUFS: { struct v4l2_requestbuffers *r = p; if (r->memory != V4L2_MEMORY_MMAP) return fail(EINVAL); if (ftruncate(fd, 4L * SLOT)) return -1; return 0; }
    case VIDIOC_QUERYBUF: { struct v4l2_buffer *b = p; b->length = SLOT; b->m.offset = b->index * SLOT; return 0; }
    case VIDIOC_QBUF: { struct v4l2_buffer *b = p; queued[b->index] = 1; return 0; }
    case VIDIOC_STREAMON: if (*(int *)p != V4L2_BUF_TYPE_VIDEO_CAPTURE) return fail(EINVAL); if (getenv("FAKE_CAMERA_FULL")) return fail(ENOSPC); on = 1; SAY("on\n"); return 0;
    case VIDIOC_STREAMOFF: if (on) SAY("off\n"); on = 0; return 0;
    case VIDIOC_DQBUF: {
      struct v4l2_buffer *b = p;
      if (!on || !queued[next]) return fail(EAGAIN);
      struct timespec wait = {0, 1000000000L / fps}; nanosleep(&wait, NULL);
      unsigned char *m = mmap(NULL, SLOT, PROT_READ | PROT_WRITE, MAP_SHARED, fd, (off_t)next * SLOT);
      if (raw) { b->bytesused = width * height * 2; for (unsigned i = 0; i < b->bytesused; i += 4) { m[i] = m[i + 2] = 76; m[i + 1] = 85; m[i + 3] = 255; } } /* red */
      else { b->bytesused = 1000; memset(m, 0, 1000); m[0] = 0xff; m[1] = 0xd8; memcpy(m + 2, &number, 4); m[998] = 0xff; m[999] = 0xd9; }
      munmap(m, SLOT);
      b->index = next; b->flags = number % 5 == 3 ? V4L2_BUF_FLAG_ERROR : 0; b->sequence = number++; queued[next] = 0; next = (next + 1) % 3; return 0; }
  }
  return fail(ENOTTY);
}
