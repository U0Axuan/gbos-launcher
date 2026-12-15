package main

import (
	"bytes"
	"encoding/binary"
	"errors"
	"image"
	"image/draw"
	"image/png"
)

const imageLimit = 4 << 20
const pixelLimit = 4 << 20

var errPicture = errors.New("invalid or oversized clipboard image")

type pictureClipboard interface {
	readPicture() ([]byte, uint32, error)
	writePicture([]byte, []byte) (uint32, error)
}

func fitsPicture(w, h int) bool {
	return w > 0 && h > 0 && w <= 4096 && h <= 4096 && w*h <= pixelLimit
}

func decodePicture(data []byte) (image.Image, error) {
	if len(data) > imageLimit {
		return nil, errPicture
	}
	cfg, e := png.DecodeConfig(bytes.NewReader(data))
	if e != nil || !fitsPicture(cfg.Width, cfg.Height) {
		return nil, errPicture
	}
	return png.Decode(bytes.NewReader(data))
}

type limitedPNG struct{ bytes.Buffer }

func (b *limitedPNG) Write(p []byte) (int, error) {
	if len(p) > imageLimit-b.Len() {
		return 0, errPicture
	}
	return b.Buffer.Write(p)
}
func encodePicture(img image.Image) ([]byte, error) {
	var b limitedPNG
	if e := png.Encode(&b, img); e != nil {
		return nil, e
	}
	return b.Bytes(), nil
}

// Only accept packed 24/32-bit BI_RGB. DIB scan lines are padded to 4 bytes.
func fromDIB(b []byte) (image.Image, error) {
	if len(b) < 40 {
		return nil, errPicture
	}
	le := binary.LittleEndian
	off := int(le.Uint32(b))
	w, h := int(int32(le.Uint32(b[4:]))), int(int32(le.Uint32(b[8:])))
	top := h < 0
	if top {
		h = -h
	}
	bits := int(le.Uint16(b[14:]))
	if (off != 40 && off != 108 && off != 124) || !fitsPicture(w, h) || le.Uint16(b[12:]) != 1 || (bits != 24 && bits != 32) || le.Uint32(b[16:]) != 0 || le.Uint32(b[32:]) != 0 {
		return nil, errPicture
	}
	step := bits / 8
	stride := (w*step + 3) &^ 3
	if len(b) < off+h*stride {
		return nil, errPicture
	}
	img := image.NewRGBA(image.Rect(0, 0, w, h))
	for y := 0; y < h; y++ {
		row := h - 1 - y
		if top {
			row = y
		}
		for x := 0; x < w; x++ {
			i := off + row*stride + x*step
			j := y*img.Stride + x*4
			img.Pix[j], img.Pix[j+1], img.Pix[j+2], img.Pix[j+3] = b[i+2], b[i+1], b[i], 255
		}
	}
	return img, nil
}

// Preserve alpha in the registered PNG, provide an opaque DIB for older apps.
func toDIB(src image.Image) []byte {
	w, h := src.Bounds().Dx(), src.Bounds().Dy()
	if !fitsPicture(w, h) {
		return nil
	}
	out := make([]byte, 40+4*w*h)
	le := binary.LittleEndian
	le.PutUint32(out, 40)
	le.PutUint32(out[4:], uint32(w))
	le.PutUint32(out[8:], uint32(h))
	le.PutUint16(out[12:], 1)
	le.PutUint16(out[14:], 32)
	dst := image.NewRGBA(image.Rect(0, 0, w, h))
	draw.Draw(dst, dst.Rect, image.White, image.Point{}, draw.Src)
	draw.Draw(dst, dst.Rect, src, src.Bounds().Min, draw.Over)
	for y := 0; y < h; y++ {
		for x := 0; x < w; x++ {
			i := y*dst.Stride + x*4
			j := 40 + ((h-y-1)*w+x)*4
			out[j], out[j+1], out[j+2] = dst.Pix[i+2], dst.Pix[i+1], dst.Pix[i]
		}
	}
	return out
}
