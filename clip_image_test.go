package main

import (
	"bytes"
	"encoding/binary"
	"image"
	"image/color"
	"net/http/httptest"
	"os"
	"testing"
)

func samplePic() *image.NRGBA {
	img := image.NewNRGBA(image.Rect(0, 0, 3, 2))
	img.Set(0, 0, color.NRGBA{255, 0, 12, 255})
	img.Set(1, 0, color.NRGBA{15, 210, 7, 128})
	img.Set(2, 1, color.NRGBA{0, 0, 240, 255})
	return img
}
func TestPictureFormat(t *testing.T) {
	img := samplePic()
	raw, e := encodePicture(img)
	if e != nil {
		t.Fatal(e)
	}
	decoded, e := decodePicture(raw)
	if e != nil || color.NRGBAModel.Convert(decoded.At(1, 0)) != img.At(1, 0) {
		t.Fatal("png alpha", e)
	}
	dib := toDIB(img)
	got, e := fromDIB(dib)
	if e != nil || got.At(0, 0) != (color.RGBA{255, 0, 12, 255}) || got.At(2, 1) != (color.RGBA{0, 0, 240, 255}) || got.At(0, 1) != (color.RGBA{255, 255, 255, 255}) {
		t.Fatal("bottom-up", e)
	}
	top := append([]byte(nil), dib...)
	binary.LittleEndian.PutUint32(top[8:], 0xfffffffe)
	binary.LittleEndian.PutUint16(top[14:], 24)
	top[40], top[41], top[42] = 30, 20, 10
	got, e = fromDIB(top)
	if e != nil || got.At(0, 0) != (color.RGBA{10, 20, 30, 255}) {
		t.Fatal("top down", e)
	}
	for _, offset := range []int{0, 4, 8, 12, 14, 16, 32} {
		bad := append([]byte(nil), dib...)
		binary.LittleEndian.PutUint32(bad[offset:], 0x7fffffff)
		if _, err := fromDIB(bad); err == nil {
			t.Fatal(offset)
		}
	}
	for i := 0; i < len(dib); i++ {
		if _, e := fromDIB(dib[:i]); e == nil {
			t.Fatal(i)
		}
	}
	for _, bad := range [][]byte{raw[:12], make([]byte, imageLimit+1), []byte("invalid")} {
		if _, e := decodePicture(bad); e == nil {
			t.Fatal("invalid png")
		}
	}
	if !fitsPicture(1920, 1080) || fitsPicture(3840, 2160) || fitsPicture(4097, 1) {
		t.Fatal("dimension guard")
	}
}

type fakePicture struct {
	fakeClip
	image []byte
	calls int
}

func (c *fakePicture) readPicture() ([]byte, uint32, error) { c.calls++; return c.image, c.seq, nil }
func (c *fakePicture) writePicture(p, d []byte) (uint32, error) {
	c.seq++
	c.image = p
	return c.seq, nil
}

func TestPictureOptIn(t *testing.T) {
	s := &server{busy: true, logfile: t.TempDir() + "/job", host: "127.0.0.1:12345", token: "host"}
	os.WriteFile(s.logfile+".json", []byte(`{"VM":true,"PID":87}`), 0600)
	if s.startLink() != nil {
		t.Fatal()
	}
	c := &fakePicture{}
	orig, _ := encodePicture(samplePic())
	c.writePicture(orig, nil)
	target := "http://" + s.guestHost() + "/" + s.link.key + "?exchange=clip"
	s.link.clip = &clipSession{board: c, last: c.sequence()}
	run := func(data []byte, opt bool, want int) *httptest.ResponseRecorder {
		method := "GET"
		if data != nil {
			method = "POST"
		}
		r := httptest.NewRequest(method, target, bytes.NewReader(data))
		r.Header.Set("Origin", "http://"+s.guestHost())
		r.Header.Set("X-GBOS-Clip", "1")
		if opt {
			r.Header.Set("X-GBOS-Images", "1")
		}
		if data != nil {
			r.Header.Set("Content-Type", "image/png")
		}
		rec := httptest.NewRecorder()
		s.serve(rec, r)
		if rec.Code != want {
			t.Fatalf("%d want %d", rec.Code, want)
		}
		return rec
	}
	run(orig, true, 403)
	s.link.clip.images = true
	run(orig, false, 403)
	run(nil, true, 204)
	if c.calls != 0 {
		t.Fatal("pre-session read")
	}
	run([]byte("bad"), true, 400)
	run(make([]byte, imageLimit+1), true, 413)
	run(orig, true, 204)
	run(nil, true, 204)
	if c.calls != 0 {
		t.Fatal("echo")
	}
	c.writePicture(orig, nil)
	r := run(nil, true, 200)
	if r.Header().Get("Content-Type") != "image/png" || !bytes.Equal(r.Body.Bytes(), orig) {
		t.Fatal("payload")
	}
	run(nil, true, 204)
	if c.calls != 1 {
		t.Fatal("replay")
	}
	os.WriteFile(s.logfile+".json", []byte(`{"VM":true,"PID":99}`), 0600)
	run(nil, true, 410)
}
