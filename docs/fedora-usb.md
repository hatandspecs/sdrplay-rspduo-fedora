# What Fedora shows for the RSPduo on USB

Plugged in, before any SDRplay software is installed (Fedora 45, kernel
7.3, 2026-12-19):

```
$ lsusb -d 1df7:3020
Bus 001 Device 018: ID 1df7:3020 SDRplay RSPduo

$ lsusb -t
/:  Bus 001.Port 001: Dev 001, Class=root_hub, Driver=xhci_hcd/12p, 480M
    |__ Port 003: Dev 018, If 0, Class=Vendor Specific Class, Driver=[none], 480M

$ lsusb -v -d 1df7:3020 | grep -E 'bcdUSB|idVendor|idProduct|iSerial|MaxPower'
  bcdUSB               2.00
  idVendor           0x1df7 SDRplay
  idProduct          0x3020 RSPduo
  iSerial                 0
    MaxPower              400mA

$ ls -l /dev/bus/usb/001/018
crw-rw-r--+ 1 root root 189, 17 Dec 19 14:04 /dev/bus/usb/001/018
```

| Field | Meaning |
|---|---|
| `1df7:3020` | Vendor SDRplay, product RSPduo. Names from Fedora's `hwdata`; SDRplay's installer adds `/etc/udev/hwdb.d/20-sdrplay.hwdb` later |
| `480M` | USB 2.0 high speed, the RSPduo's speed. `12M` means a bad cable or hub |
| `Driver=[none]` | Normal: the API service opens the radio from user space through libusb |
| `iSerial 0` | No serial string in the USB descriptor; the API and SoapySDR report the serial |
| `MaxPower 400mA` | Requested from the port; the datasheet gives 180 mA single tuner, 280 mA dual, before the bias-T |
| `crw-rw-r--+` | Root's node. The `+` is an ACL giving the logged-in user read-write: systemd's `70-software-radio.hwdb` marks `1df7:3020` as `ID_SOFTWARE_RADIO=1`, and `70-uaccess.rules` grants seat access to such devices. `getfacl` shows `user:<login>:rw-`. SDRplay's installer later adds `66-sdrplay.rules`, opening `1df7:*` to all users (mode 0666) |

The device number (018) changes on every replug; the ID does not.
