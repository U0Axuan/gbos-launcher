#!/bin/sh
# Run from repository root. Match the 36-unit vector logo in page.html.
set -eu
trap 'rm -f winres/gbos.png' EXIT
convert -size 576x576 xc:none -draw "scale 16,16 fill '#305ee5' roundrectangle 0,0 36,36 11,11 fill white polygon 7,13 18,7 29,13 18,19 fill none stroke '#b4ddff' stroke-width 2.3 polyline 7,18 18,24 29,18 polyline 7,23 18,29 29,23" -resize 256x256 -depth 8 PNG32:winres/gbos.png
go run github.com/tc-hib/go-winres@v0.3.3 make --arch amd64
