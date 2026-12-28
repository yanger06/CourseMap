"""Windows 个人凭据。凭据只用于固定的 DeepSeek HTTPS 端点。"""
import ctypes as ct
from ctypes import wintypes as wt
import sys

BASE = 'https://api.deepseek.com'
TARGET = 'CourseMap:api.deepseek.com'


class Credential(ct.Structure):
    _fields_ = [('Flags', wt.DWORD), ('Type', wt.DWORD), ('TargetName', wt.LPWSTR),
                ('Comment', wt.LPWSTR), ('LastWritten', wt.FILETIME), ('CredentialBlobSize', wt.DWORD),
                ('CredentialBlob', ct.c_void_p), ('Persist', wt.DWORD), ('AttributeCount', wt.DWORD),
                ('Attributes', ct.c_void_p), ('TargetAlias', wt.LPWSTR), ('UserName', wt.LPWSTR)]


def load_key():
    if sys.platform != 'win32':
        return ''
    lib = ct.WinDLL('advapi32', use_last_error=True)
    record = ct.POINTER(Credential)()
    if not lib.CredReadW(TARGET, 1, 0, ct.byref(record)):
        return ''
    try:
        return ct.string_at(record.contents.CredentialBlob, record.contents.CredentialBlobSize).decode('utf-16-le')
    finally:
        lib.CredFree(record)


def save_key(key):
    buf = ct.create_unicode_buffer(key)
    record = Credential(Type=1, TargetName=TARGET, UserName='CourseMap',
                        CredentialBlobSize=len(key.encode('utf-16-le')), CredentialBlob=ct.addressof(buf),
                        Persist=2)
    lib = ct.WinDLL('advapi32', use_last_error=True)
    if not lib.CredWriteW(ct.byref(record), 0):
        raise ct.WinError(ct.get_last_error())


def forget_key():
    lib = ct.WinDLL('advapi32', use_last_error=True)
    if not lib.CredDeleteW(TARGET, 1, 0) and ct.get_last_error() != 1168:
        raise ct.WinError(ct.get_last_error())
