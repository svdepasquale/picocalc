# Stop the PicoCalc's panel refresh while core1 pushes a frame: the panel's
# DMA channel (the one writing SPI1's data register) busy. Reset between
# frames, core1 can leave the pico-sdk alarm pool's spin lock taken, and
# core0 then spins on it for good. Run by tools/deploy.sh and put in front of
# device test runs by tools/test_device.sh. When no channel feeds the panel
# (another driver or firmware) or the one that does never gets busy (the
# refresh already stopped), it raises and leaves the refresh alone: stopping
# it at an arbitrary point is the hang this file is here to avoid.
try:
    import picocalc as _pc
except ImportError:  # not a PicoCalc firmware: no refresh to stop
    _pc = None
if _pc is not None:
    from machine import mem32 as _m32

    _ctrl = 0
    for _ch in range(16):
        if _m32[0x50000004 + _ch * 64] == 0x40088008:
            _ctrl = 0x5000000C + _ch * 64
    if not _ctrl:
        raise RuntimeError("no DMA channel feeds the panel: refresh left on")
    _n = 0
    while not _m32[_ctrl] & 0x04000000:
        _n += 1
        if _n == 20000:
            raise RuntimeError("the panel's DMA never got busy (stopped already?): refresh left alone")
    _pc.display.stopRefresh()
