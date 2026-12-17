"""WASAPI Process Loopback COM interfaces, ctypes structures, and constants."""

import ctypes
import sys
import threading

# comtypes inicializa el apartamento COM del hilo que lo importa. Según el orden
# de arranque el hilo principal puede quedar en MTA (soundcard) o en STA (lo que
# ya lo inicializó antes: Tk, pygame, un servicio). Si forzamos un modo distinto
# al vigente, `import comtypes` explota con RPC_E_CHANGED_MODE y la lista de apps
# con audio queda vacía. Preguntamos primero qué hay y nos adaptamos.
_ole32 = ctypes.windll.ole32
_hr = _ole32.CoInitializeEx(None, 0)  # 0 = COINIT_MULTITHREADED
setattr(sys, "coinit_flags", 0 if _hr in (0, 1) else 2)  # 2 = COINIT_APARTMENTTHREADED
del _ole32

from ctypes import POINTER, c_int, c_uint32, c_uint64, c_void_p  # noqa: E402
from ctypes.wintypes import DWORD, HANDLE, WORD  # noqa: E402

from comtypes import COMMETHOD, COMObject, GUID, HRESULT, IUnknown  # noqa: E402

# --- WASAPI / Process Loopback constants ------------------------------------

# Virtual device path that routes a process' render stream into a capture client.
VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK = "VAD\\Process_Loopback"

AUDCLNT_SHAREMODE_SHARED = 0
AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000

# AUDIOCLIENT_ACTIVATION_TYPE
AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK = 1
# PROCESS_LOOPBACK_MODE
PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE = 0

# Audio format tags
WAVE_FORMAT_IEEE_FLOAT = 0x0003

# PROPVARIANT variant type for a counted byte blob.
VT_BLOB = 0x0041

# AUDCLNT_BUFFERFLAGS
AUDCLNT_BUFFERFLAGS_SILENT = 0x2

# Reference time is in 100-ns units. Ask for a generous buffer.
REFTIMES_PER_SEC = 10_000_000


# --- Structures -------------------------------------------------------------


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [
        ("wFormatTag", WORD),
        ("nChannels", WORD),
        ("nSamplesPerSec", DWORD),
        ("nAvgBytesPerSec", DWORD),
        ("nBlockAlign", WORD),
        ("wBitsPerSample", WORD),
        ("cbSize", WORD),
    ]


class AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS(ctypes.Structure):
    _fields_ = [
        ("TargetProcessId", DWORD),
        ("ProcessLoopbackMode", c_int),
    ]


class AUDIOCLIENT_ACTIVATION_PARAMS(ctypes.Structure):
    # The real struct has a union, but PROCESS_LOOPBACK is the only variant we
    # use, so a flat layout matches the memory layout exactly.
    _fields_ = [
        ("ActivationType", c_int),
        ("ProcessLoopbackParams", AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS),
    ]


class _BLOB(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("pBlobData", c_void_p)]


class PROPVARIANT(ctypes.Structure):
    # Minimal PROPVARIANT: vt + padding + the largest member we touch (BLOB).
    _fields_ = [
        ("vt", WORD),
        ("wReserved1", WORD),
        ("wReserved2", WORD),
        ("wReserved3", WORD),
        ("blob", _BLOB),
        ("_pad", ctypes.c_byte * 8),
    ]


# --- COM interfaces ---------------------------------------------------------


class IAudioCaptureClient(IUnknown):
    _iid_ = GUID("{C8ADBD64-E71E-48a0-A4DE-185C395CD317}")
    _methods_ = [
        COMMETHOD(
            [], HRESULT, "GetBuffer",
            (["out"], POINTER(POINTER(ctypes.c_byte)), "ppData"),
            (["out"], POINTER(c_uint32), "pNumFramesToRead"),
            (["out"], POINTER(DWORD), "pdwFlags"),
            (["out"], POINTER(c_uint64), "pu64DevicePosition"),
            (["out"], POINTER(c_uint64), "pu64QPCPosition"),
        ),
        COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], c_uint32, "NumFramesRead")),
        COMMETHOD(
            [], HRESULT, "GetNextPacketSize",
            (["out"], POINTER(c_uint32), "pNumFramesInNextPacket"),
        ),
    ]


class IAudioClient(IUnknown):
    _iid_ = GUID("{1CB9AD4C-DBFA-4c32-B178-C2F568A703B2}")
    _methods_ = [
        COMMETHOD(
            [], HRESULT, "Initialize",
            (["in"], DWORD, "ShareMode"),
            (["in"], DWORD, "StreamFlags"),
            (["in"], ctypes.c_longlong, "hnsBufferDuration"),
            (["in"], ctypes.c_longlong, "hnsPeriodicity"),
            (["in"], POINTER(WAVEFORMATEX), "pFormat"),
            (["in"], POINTER(GUID), "AudioSessionGuid"),
        ),
        COMMETHOD([], HRESULT, "GetBufferSize", (["out"], POINTER(c_uint32), "p")),
        COMMETHOD([], HRESULT, "GetStreamLatency", (["out"], POINTER(ctypes.c_longlong), "p")),
        COMMETHOD([], HRESULT, "GetCurrentPadding", (["out"], POINTER(c_uint32), "p")),
        COMMETHOD(
            [], HRESULT, "IsFormatSupported",
            (["in"], DWORD, "ShareMode"),
            (["in"], POINTER(WAVEFORMATEX), "pFormat"),
            (["out"], POINTER(POINTER(WAVEFORMATEX)), "ppClosestMatch"),
        ),
        COMMETHOD([], HRESULT, "GetMixFormat", (["out"], POINTER(POINTER(WAVEFORMATEX)), "pp")),
        COMMETHOD(
            [], HRESULT, "GetDevicePeriod",
            (["out"], POINTER(ctypes.c_longlong), "pDefault"),
            (["out"], POINTER(ctypes.c_longlong), "pMinimum"),
        ),
        COMMETHOD([], HRESULT, "Start"),
        COMMETHOD([], HRESULT, "Stop"),
        COMMETHOD([], HRESULT, "Reset"),
        COMMETHOD([], HRESULT, "SetEventHandle", (["in"], HANDLE, "eventHandle")),
        COMMETHOD(
            [], HRESULT, "GetService",
            (["in"], POINTER(GUID), "riid"),
            (["out"], POINTER(POINTER(IUnknown)), "ppv"),
        ),
    ]


class IActivateAudioInterfaceAsyncOperation(IUnknown):
    _iid_ = GUID("{72A22D78-CDE4-431D-B8CC-843A71199B6D}")
    _methods_ = [
        COMMETHOD(
            [], HRESULT, "GetActivateResult",
            (["out"], POINTER(HRESULT), "activateResult"),
            (["out"], POINTER(POINTER(IUnknown)), "activatedInterface"),
        ),
    ]


class IActivateAudioInterfaceCompletionHandler(IUnknown):
    _iid_ = GUID("{41D949AB-9862-444A-80F6-C261334DA5EB}")
    _methods_ = [
        COMMETHOD(
            [], HRESULT, "ActivateCompleted",
            (["in"], POINTER(IActivateAudioInterfaceAsyncOperation), "activateOperation"),
        ),
    ]


IID_IAudioClient = IAudioClient._iid_
IID_IAudioCaptureClient = IAudioCaptureClient._iid_


class IAgileObject(IUnknown):
    """Marker interface: declares the object safe to call from any apartment.

    ``ActivateAudioInterfaceAsync`` marshals the completion callback across
    threads and rejects a non-agile handler with E_ILLEGAL_METHOD_CALL, so the
    handler must answer QueryInterface(IAgileObject) successfully.
    """

    _iid_ = GUID("{94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90}")
    _methods_ = []


class _CompletionHandler(COMObject):
    """Receives the async activation result and unblocks the caller."""

    _com_interfaces_ = [IActivateAudioInterfaceCompletionHandler, IAgileObject]

    def __init__(self):
        super().__init__()
        self.event = threading.Event()
        self.operation = None

    def ActivateCompleted(self, _this, activateOperation):  # noqa: N802 (COM name)
        self.operation = activateOperation
        self.event.set()
        return 0
