import ctypes
from ctypes import wintypes
from typing import Optional
import numpy as np

import win_display

_d3d11 = ctypes.WinDLL("d3d11")
_dxgi = ctypes.WinDLL("dxgi")


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _DXGI_SAMPLE_DESC(ctypes.Structure):
    _fields_ = [("Count", wintypes.UINT), ("Quality", wintypes.UINT)]


class _D3D11_TEXTURE2D_DESC(ctypes.Structure):
    _fields_ = [
        ("Width", wintypes.UINT),
        ("Height", wintypes.UINT),
        ("MipLevels", wintypes.UINT),
        ("ArraySize", wintypes.UINT),
        ("Format", wintypes.UINT),
        ("SampleDesc", _DXGI_SAMPLE_DESC),
        ("Usage", wintypes.UINT),
        ("BindFlags", wintypes.UINT),
        ("CPUAccessFlags", wintypes.UINT),
        ("MiscFlags", wintypes.UINT),
    ]


class _D3D11_MAPPED_SUBRESOURCE(ctypes.Structure):
    _fields_ = [
        ("pData", ctypes.c_void_p),
        ("RowPitch", wintypes.UINT),
        ("DepthPitch", wintypes.UINT),
    ]


class _DXGI_OUTPUT_DESC(ctypes.Structure):
    _fields_ = [
        ("DeviceName", wintypes.WCHAR * 32),
        ("DesktopCoordinates", wintypes.LONG * 4),
        ("AttachedToDesktop", wintypes.BOOL),
        ("Rotation", wintypes.UINT),
        ("Monitor", wintypes.HANDLE),
    ]


class _DXGI_OUTDUPL_POINTER_POSITION(ctypes.Structure):
    _fields_ = [
        ("Position", wintypes.POINT),
        ("Visible", wintypes.BOOL),
    ]


class _DXGI_OUTDUPL_FRAME_INFO(ctypes.Structure):
    _fields_ = [
        ("LastPresentTime", ctypes.c_int64),
        ("LastMouseUpdateTime", ctypes.c_int64),
        ("AccumulatedFrames", wintypes.UINT),
        ("RectsCoalesced", wintypes.BOOL),
        ("ProtectedContentMaskedOut", wintypes.BOOL),
        ("PointerPosition", _DXGI_OUTDUPL_POINTER_POSITION),
        ("TotalMetadataBufferSize", wintypes.UINT),
        ("PointerShapeBufferSize", wintypes.UINT),
    ]


_IID_IDXGIFactory1 = _GUID(
    0x770AAE78, 0xF26F, 0x4DBA, (0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87)
)
_IID_IDXGIOutput1 = _GUID(
    0x00CDDEA8, 0x939B, 0x4B83, (0xA3, 0x40, 0xA6, 0x85, 0x22, 0x66, 0x66, 0xCC)
)
_IID_ID3D11Texture2D = _GUID(
    0x6F15AAF2, 0xD208, 0x4E89, (0x9A, 0xB4, 0x48, 0x95, 0x35, 0xD3, 0x4F, 0x9C)
)

_DXGI_ERROR_WAIT_TIMEOUT = 0x887A0027
_DXGI_ERROR_ACCESS_LOST = 0x887A0026

_dxgi.CreateDXGIFactory1.argtypes = [ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
_dxgi.CreateDXGIFactory1.restype = ctypes.c_long

_d3d11.D3D11CreateDevice.argtypes = [
    ctypes.c_void_p,
    wintypes.UINT,
    wintypes.HANDLE,
    wintypes.UINT,
    ctypes.c_void_p,
    wintypes.UINT,
    wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p),
    ctypes.POINTER(wintypes.UINT),
    ctypes.POINTER(ctypes.c_void_p),
]
_d3d11.D3D11CreateDevice.restype = ctypes.c_long


def _vtbl(ptr: ctypes.c_void_p):
    return ctypes.cast(
        ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0],
        ctypes.POINTER(ctypes.c_void_p),
    )


def _release(ptr: Optional[ctypes.c_void_p]) -> None:
    if ptr and ptr.value:
        try:
            vt = _vtbl(ptr)
            ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt[2])(ptr)
        except Exception:
            pass
        ptr.value = None


class DxgiDuplicator:
    """Zero-dependency ctypes DXGI Desktop Duplication grabber (~1-3ms/frame on RTX 4060 / 780M)."""

    def __init__(self):
        self._display_index: int = -1
        self._device_name: str = ""
        self._dev = ctypes.c_void_p()
        self._ctx = ctypes.c_void_p()
        self._dupl = ctypes.c_void_p()
        self._staging = [ctypes.c_void_p(), ctypes.c_void_p()]
        self._stg_idx: int = 0
        self._pending_idx: int = -1
        self._wh: tuple[int, int] = (0, 0)
        self._src_wh: tuple[int, int] = (0, 0)
        self._mip_tex = ctypes.c_void_p()
        self._mip_srv = ctypes.c_void_p()
        self._half_mode: bool = False
        self._buf: Optional[np.ndarray] = None
        self._has_frame: bool = False
        self._fail_until: float = 0.0
        self.last_error: str = ""

        # Bound COM function pointers
        self._fn_create_tex = None
        self._fn_create_srv = None
        self._fn_copy_sub = None
        self._fn_copy_res = None
        self._fn_gen_mips = None
        self._fn_map = None
        self._fn_unmap = None
        self._fn_acquire = None
        self._fn_release_frame = None

    def _resolve_target_device_name(self, display_index: int) -> str:
        try:
            displays = win_display.list_displays()
            if 0 <= display_index < len(displays):
                return str(displays[display_index].get("device_name", ""))
            if displays:
                return str(displays[0].get("device_name", ""))
        except Exception:
            pass
        return ""

    def _init_for_display(self, display_index: int) -> bool:
        self.close()
        target_name = self._resolve_target_device_name(display_index)

        fac = ctypes.c_void_p()
        if _dxgi.CreateDXGIFactory1(ctypes.byref(_IID_IDXGIFactory1), ctypes.byref(fac)) != 0 or not fac.value:
            return False

        chosen_adp = ctypes.c_void_p()
        chosen_out = ctypes.c_void_p()
        chosen_name = ""
        all_candidates: list[tuple[int, int, str]] = []

        try:
            fvt = _vtbl(fac)
            enum_adp = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p)
            )(fvt[12])
            ai = 0
            while True:
                adp = ctypes.c_void_p()
                if enum_adp(fac, ai, ctypes.byref(adp)) != 0 or not adp.value:
                    break
                avt = _vtbl(adp)
                enum_out = ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p)
                )(avt[7])
                oi = 0
                found_here = False
                while True:
                    out = ctypes.c_void_p()
                    if enum_out(adp, oi, ctypes.byref(out)) != 0 or not out.value:
                        break
                    ovt = _vtbl(out)
                    get_desc = ctypes.WINFUNCTYPE(
                        ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_DXGI_OUTPUT_DESC)
                    )(ovt[7])
                    od = _DXGI_OUTPUT_DESC()
                    if get_desc(out, ctypes.byref(od)) == 0 and od.AttachedToDesktop:
                        dname = od.DeviceName
                        all_candidates.append((ai, oi, dname))
                        if target_name and dname.lower() == target_name.lower():
                            chosen_adp = adp
                            chosen_out = out
                            chosen_name = dname
                            found_here = True
                            break
                        if not target_name and len(all_candidates) - 1 == display_index:
                            chosen_adp = adp
                            chosen_out = out
                            chosen_name = dname
                            found_here = True
                            break
                    _release(out)
                    oi += 1
                if found_here:
                    break
                _release(adp)
                ai += 1

            if not chosen_out.value or not chosen_adp.value:
                self.last_error = f"output_not_found target={target_name!r} cands={all_candidates}"
                return False

            # Query IDXGIOutput1
            ovt = _vtbl(chosen_out)
            out1 = ctypes.c_void_p()
            hr_qi = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)
            )(ovt[0])(chosen_out, ctypes.byref(_IID_IDXGIOutput1), ctypes.byref(out1))
            if hr_qi != 0 or not out1.value:
                self.last_error = f"qi_out1_err={hex(hr_qi & 0xffffffff)}"
                return False

            try:
                dev = ctypes.c_void_p()
                ctx = ctypes.c_void_p()
                fl = wintypes.UINT()
                hr_dev = _d3d11.D3D11CreateDevice(
                    chosen_adp, 0, None, 0x20, None, 0, 7,
                    ctypes.byref(dev), ctypes.byref(fl), ctypes.byref(ctx),
                )
                if hr_dev != 0 or not dev.value or not ctx.value:
                    self.last_error = f"d3d11_dev_err={hex(hr_dev & 0xffffffff)}"
                    _release(dev)
                    _release(ctx)
                    return False

                o1vt = _vtbl(out1)
                dupl = ctypes.c_void_p()
                hr_dup = ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
                )(o1vt[22])(out1, dev, ctypes.byref(dupl))
                if hr_dup != 0 or not dupl.value:
                    self.last_error = f"dup_out_err={hex(hr_dup & 0xffffffff)} target={chosen_name}"
                    _release(dev)
                    _release(ctx)
                    return False
                self.last_error = "ok"

                self._dev = dev
                self._ctx = ctx
                self._dupl = dupl
                self._display_index = display_index
                self._device_name = chosen_name

                dvt = _vtbl(dev)
                cvt = _vtbl(ctx)
                dupvt = _vtbl(dupl)
                self._fn_create_tex = ctypes.WINFUNCTYPE(
                    ctypes.c_long,
                    ctypes.c_void_p,
                    ctypes.POINTER(_D3D11_TEXTURE2D_DESC),
                    ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_void_p),
                )(dvt[5])
                self._fn_create_srv = ctypes.WINFUNCTYPE(
                    ctypes.c_long,
                    ctypes.c_void_p,
                    ctypes.c_void_p,
                    ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_void_p),
                )(dvt[7])
                self._fn_map = ctypes.WINFUNCTYPE(
                    ctypes.c_long,
                    ctypes.c_void_p,
                    ctypes.c_void_p,
                    wintypes.UINT,
                    wintypes.UINT,
                    wintypes.UINT,
                    ctypes.POINTER(_D3D11_MAPPED_SUBRESOURCE),
                )(cvt[14])
                self._fn_unmap = ctypes.WINFUNCTYPE(
                    None, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT
                )(cvt[15])
                self._fn_copy_sub = ctypes.WINFUNCTYPE(
                    None,
                    ctypes.c_void_p,
                    ctypes.c_void_p,
                    wintypes.UINT,
                    wintypes.UINT,
                    wintypes.UINT,
                    wintypes.UINT,
                    ctypes.c_void_p,
                    wintypes.UINT,
                    ctypes.c_void_p,
                )(cvt[46])
                self._fn_copy_res = ctypes.WINFUNCTYPE(
                    None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
                )(cvt[47])
                self._fn_gen_mips = ctypes.WINFUNCTYPE(
                    None, ctypes.c_void_p, ctypes.c_void_p
                )(cvt[54])
                self._fn_acquire = ctypes.WINFUNCTYPE(
                    ctypes.c_long,
                    ctypes.c_void_p,
                    wintypes.UINT,
                    ctypes.POINTER(_DXGI_OUTDUPL_FRAME_INFO),
                    ctypes.POINTER(ctypes.c_void_p),
                )(dupvt[8])
                self._fn_release_frame = ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p
                )(dupvt[14])
                return True
            finally:
                _release(out1)
        finally:
            _release(chosen_out)
            _release(chosen_adp)
            _release(fac)

    def _ensure_staging(self, src_w: int, src_h: int, fmt: int, want_half: bool) -> bool:
        use_half = bool(want_half and src_w >= 1920 and (src_w & 1) == 0 and (src_h & 1) == 0)
        out_w = (src_w // 2) if use_half else src_w
        out_h = (src_h // 2) if use_half else src_h

        if (
            self._staging[0].value
            and self._staging[1].value
            and self._wh == (out_w, out_h)
            and self._src_wh == (src_w, src_h)
            and self._half_mode == use_half
            and self._buf is not None
            and (not use_half or (self._mip_tex.value and self._mip_srv.value))
        ):
            return True

        _release(self._staging[0])
        _release(self._staging[1])
        _release(self._mip_srv)
        _release(self._mip_tex)
        self._pending_idx = -1
        self._stg_idx = 0
        self._has_frame = False

        if use_half:
            # GPU hardware 2x box-filter downsample texture (0.15ms in VRAM, cuts staging readback by 75%!)
            mtd = _D3D11_TEXTURE2D_DESC(
                Width=src_w,
                Height=src_h,
                MipLevels=2,
                ArraySize=1,
                Format=fmt,
                SampleDesc=_DXGI_SAMPLE_DESC(1, 0),
                Usage=0,  # D3D11_USAGE_DEFAULT
                BindFlags=0x08 | 0x20,  # SHADER_RESOURCE | RENDER_TARGET
                CPUAccessFlags=0,
                MiscFlags=0x01,  # D3D11_RESOURCE_MISC_GENERATE_MIPS
            )
            mtex = ctypes.c_void_p()
            msrv = ctypes.c_void_p()
            if (
                self._fn_create_tex(self._dev, ctypes.byref(mtd), None, ctypes.byref(mtex)) == 0
                and mtex.value
                and self._fn_create_srv(self._dev, mtex, None, ctypes.byref(msrv)) == 0
                and msrv.value
            ):
                self._mip_tex = mtex
                self._mip_srv = msrv
            else:
                _release(msrv)
                _release(mtex)
                use_half = False
                out_w, out_h = src_w, src_h

        td = _D3D11_TEXTURE2D_DESC(
            Width=out_w,
            Height=out_h,
            MipLevels=1,
            ArraySize=1,
            Format=fmt,
            SampleDesc=_DXGI_SAMPLE_DESC(1, 0),
            Usage=3,  # D3D11_USAGE_STAGING
            BindFlags=0,
            CPUAccessFlags=0x20000,  # D3D11_CPU_ACCESS_READ
            MiscFlags=0,
        )
        for i in range(2):
            stg = ctypes.c_void_p()
            if self._fn_create_tex(self._dev, ctypes.byref(td), None, ctypes.byref(stg)) != 0 or not stg.value:
                _release(self._staging[0])
                _release(self._staging[1])
                _release(self._mip_srv)
                _release(self._mip_tex)
                return False
            self._staging[i] = stg
        self._wh = (out_w, out_h)
        self._src_wh = (src_w, src_h)
        self._half_mode = use_half
        self._buf = np.empty((out_h, out_w, 4), dtype=np.uint8)
        return True

    def _map_staging(self, idx: int) -> bool:
        w, h = self._wh
        mapped = _D3D11_MAPPED_SUBRESOURCE()
        hr_map = self._fn_map(self._ctx, self._staging[idx], 0, 1, 0, ctypes.byref(mapped))
        if hr_map != 0 or not mapped.pData:
            self.last_error = f"map_err={hex(hr_map & 0xffffffff)}"
            return False
        try:
            row_bytes = w * 4
            pitch = int(mapped.RowPitch)
            if pitch < row_bytes:
                self.last_error = f"bad_pitch={pitch} row={row_bytes}"
                return False
            if pitch == row_bytes:
                ctypes.memmove(self._buf.ctypes.data, mapped.pData, h * row_bytes)
            else:
                src_view = np.ctypeslib.as_array(
                    (ctypes.c_uint8 * (h * pitch)).from_address(mapped.pData)
                ).reshape(h, pitch)
                np.copyto(self._buf.reshape(h, row_bytes), src_view[:, :row_bytes])
            self._has_frame = True
            self.last_error = "ok"
            return True
        finally:
            self._fn_unmap(self._ctx, self._staging[idx], 0)

    def grab(
        self, display_index: int, timeout_ms: int = 0, want_half: bool = False
    ) -> tuple[Optional[np.ndarray], int, int, bool]:
        """Double-buffered DXGI Desktop Duplication grabber (~1-3ms, avoids GPU sync stall)."""
        import time

        now = time.monotonic()
        if now < self._fail_until:
            return None, 0, 0, False

        if self._display_index != display_index or not self._dupl.value:
            if not self._init_for_display(display_index):
                self._fail_until = now + 2.0
                return None, 0, 0, False

        finfo = _DXGI_OUTDUPL_FRAME_INFO()
        desk_res = ctypes.c_void_p()
        hr = self._fn_acquire(self._dupl, int(timeout_ms), ctypes.byref(finfo), ctypes.byref(desk_res))
        hr_u = hr & 0xFFFFFFFF

        if hr_u == _DXGI_ERROR_WAIT_TIMEOUT:
            if self._pending_idx >= 0:
                idx = self._pending_idx
                self._pending_idx = -1
                if self._map_staging(idx):
                    return self._buf, self._src_wh[0], self._src_wh[1], True
            if self._has_frame and self._buf is not None and self._half_mode == bool(want_half and self._src_wh[0] >= 1920):
                return self._buf, self._src_wh[0], self._src_wh[1], False
            # Nudge DWM compositor with 0-delta mouse move so static desktop emits an immediate frame
            try:
                ctypes.windll.user32.mouse_event(0x0001, 0, 0, 0, 0)
            except Exception:
                pass
            hr = self._fn_acquire(self._dupl, 90, ctypes.byref(finfo), ctypes.byref(desk_res))
            hr_u = hr & 0xFFFFFFFF
            if hr_u == _DXGI_ERROR_WAIT_TIMEOUT:
                if self._buf is not None and self._wh[0] > 0:
                    return self._buf, self._src_wh[0], self._src_wh[1], False
                self.last_error = "wait_timeout_initial"
                return None, 0, 0, False

        if hr_u != 0 or not desk_res.value:
            self.last_error = f"acquire_err={hex(hr_u)}"
            if hr_u == _DXGI_ERROR_ACCESS_LOST:
                self.close()
            else:
                self.close()
                self._fail_until = now + 1.5
            return None, 0, 0, False

        try:
            expected_half = bool(want_half and self._src_wh[0] >= 1920)
            if self._has_frame and finfo.LastPresentTime == 0 and self._buf is not None and self._half_mode == expected_half:
                if self._pending_idx >= 0:
                    idx = self._pending_idx
                    self._pending_idx = -1
                    if self._map_staging(idx):
                        return self._buf, self._src_wh[0], self._src_wh[1], True
                return self._buf, self._src_wh[0], self._src_wh[1], False

            rvt = _vtbl(desk_res)
            tex2d = ctypes.c_void_p()
            hr_t = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)
            )(rvt[0])(desk_res, ctypes.byref(_IID_ID3D11Texture2D), ctypes.byref(tex2d))
            if hr_t != 0 or not tex2d.value:
                self.last_error = f"qi_tex2d_err={hex(hr_t & 0xffffffff)}"
                return None, 0, 0, False

            try:
                tvt = _vtbl(tex2d)
                desc = _D3D11_TEXTURE2D_DESC()
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.POINTER(_D3D11_TEXTURE2D_DESC))(tvt[10])(
                    tex2d, ctypes.byref(desc)
                )
                w, h, fmt = int(desc.Width), int(desc.Height), int(desc.Format)
                # Only 32-bit BGRA/BGRX 8-bit UNORM formats match the 4-byte staging buffer;
                # reject 10-bit/16-bit HDR formats so LiveFrameHub falls back cleanly.
                if fmt not in (87, 88, 91, 93):
                    self.last_error = f"unsupported_dxgi_fmt={fmt}"
                    return None, 0, 0, False
                if w <= 0 or h <= 0 or not self._ensure_staging(w, h, fmt, want_half):
                    self.last_error = f"staging_err w={w} h={h} fmt={fmt}"
                    return None, 0, 0, False

                cur = self._stg_idx
                if self._half_mode and self._mip_tex.value and self._mip_srv.value:
                    self._fn_copy_sub(self._ctx, self._mip_tex, 0, 0, 0, 0, tex2d, 0, None)
                    self._fn_gen_mips(self._ctx, self._mip_srv)
                    self._fn_copy_sub(self._ctx, self._staging[cur], 0, 0, 0, 0, self._mip_tex, 1, None)
                else:
                    self._fn_copy_res(self._ctx, self._staging[cur], tex2d)

                self._stg_idx = 1 - cur
                prev = self._pending_idx
                self._pending_idx = cur

                if not self._has_frame:
                    self._pending_idx = -1
                    if not self._map_staging(cur):
                        return None, 0, 0, False
                    return self._buf, w, h, True

                if prev < 0:
                    return self._buf, w, h, False

                if not self._map_staging(prev):
                    return None, 0, 0, False
                return self._buf, w, h, True
            finally:
                _release(tex2d)
        finally:
            _release(desk_res)
            try:
                self._fn_release_frame(self._dupl)
            except Exception:
                pass

    def close(self) -> None:
        _release(self._staging[0])
        _release(self._staging[1])
        _release(self._mip_srv)
        _release(self._mip_tex)
        self._pending_idx = -1
        self._stg_idx = 0
        _release(self._dupl)
        _release(self._ctx)
        _release(self._dev)
        self._wh = (0, 0)
        self._src_wh = (0, 0)
        self._half_mode = False
        self._buf = None
        self._has_frame = False
        self._display_index = -1
        self._device_name = ""
