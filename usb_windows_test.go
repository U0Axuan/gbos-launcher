package main

import (
	"encoding/json"
	"testing"
)

func TestCompositeUSB(t *testing.T) {
	raw, err := readUSBInventory(`
 function Get-CimInstance($name,$Filter,$ErrorAction){
 if($name -eq 'Win32_SystemDriver'){return}
 foreach($row in @('Camera,IR,USB\VID_17EF&PID_482F&MI_02\A,usbvideo','Camera,RGB,USB\VID_17EF&PID_482F&MI_00\B,usbvideo','USB,Parent,USB\VID_17EF&PID_482F\C,usbccgp','Bluetooth,Intel,USB\VID_8087&PID_0032\D,BTHUSB')){
 $v=$row.Split(',')
 [pscustomobject]@{Present=$true;PNPClass=$v[0];Name=$v[1];DeviceID=$v[2];Service=$v[3]}
 }
 }
`)
	if err != nil {
		t.Fatal(err)
	}
	var r struct {
		Devices []struct {
			ID, Driver string
			Physical   int
		}
	}
	if json.Unmarshal(raw, &r) != nil || len(r.Devices) != 3 || r.Devices[0].Physical != 1 || r.Devices[1].ID != "17EF:482F" || r.Devices[2].ID != "8087:0032" || r.Devices[2].Driver != "BTHUSB" {
		t.Fatal(string(raw))
	}
}
