"""App-specific macOS generic-password records. No shell/argv secret transport."""
import ctypes as C
import json
import sys

SERVICE='org.inksight.gmail.readonly.v1'

class KeychainError(RuntimeError):pass

class Store:
    def __init__(self):
        if sys.platform!='darwin':raise KeychainError('gmail_requires_macos_keychain')
        self.cf=C.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
        self.sec=C.CDLL('/System/Library/Frameworks/Security.framework/Security')
        self.cf.CFStringCreateWithCString.argtypes=[C.c_void_p,C.c_char_p,C.c_uint32];self.cf.CFStringCreateWithCString.restype=C.c_void_p
        self.cf.CFDataCreate.argtypes=[C.c_void_p,C.c_void_p,C.c_long];self.cf.CFDataCreate.restype=C.c_void_p
        self.cf.CFDictionaryCreate.argtypes=[C.c_void_p,C.POINTER(C.c_void_p),C.POINTER(C.c_void_p),C.c_long,C.c_void_p,C.c_void_p];self.cf.CFDictionaryCreate.restype=C.c_void_p
        self.cf.CFRelease.argtypes=[C.c_void_p]
        self.cf.CFDataGetLength.argtypes=[C.c_void_p];self.cf.CFDataGetLength.restype=C.c_long
        self.cf.CFDataGetBytePtr.argtypes=[C.c_void_p];self.cf.CFDataGetBytePtr.restype=C.c_void_p
        for name in ('SecItemCopyMatching','SecItemAdd','SecItemUpdate'):
            getattr(self.sec,name).argtypes=[C.c_void_p,C.c_void_p];getattr(self.sec,name).restype=C.c_int32
        self.sec.SecItemDelete.argtypes=[C.c_void_p];self.sec.SecItemDelete.restype=C.c_int32

    def constant(self,name):return C.c_void_p.in_dll(self.sec,name).value
    def string(self,value):return self.cf.CFStringCreateWithCString(None,value.encode(),0x08000100)
    def dictionary(self,pairs):
        keys=(C.c_void_p*len(pairs))(*[k for k,v in pairs]);values=(C.c_void_p*len(pairs))(*[v for k,v in pairs])
        return self.cf.CFDictionaryCreate(None,keys,values,len(pairs),None,None)

    def perform(self,account,mode,value=None):
        if account not in {'desktop_client','oauth_tokens','sender_policy'}:raise KeychainError('invalid_gmail_record')
        owned=[]
        try:
            service=self.string(SERVICE);name=self.string(account);owned += [service,name]
            pairs=[(self.constant('kSecClass'),self.constant('kSecClassGenericPassword')),
                   (self.constant('kSecAttrService'),service),(self.constant('kSecAttrAccount'),name)]
            if mode=='read':pairs.append((self.constant('kSecReturnData'),C.c_void_p.in_dll(self.cf,'kCFBooleanTrue').value))
            query=self.dictionary(pairs);owned.append(query)
            if mode=='read':
                result=C.c_void_p();status=self.sec.SecItemCopyMatching(query,C.byref(result))
                if status==-25300:return None
                if status:raise KeychainError('gmail_keychain_read_'+str(status))
                owned.append(result.value)
                raw=C.string_at(self.cf.CFDataGetBytePtr(result),self.cf.CFDataGetLength(result))
                return json.loads(raw)
            if mode=='delete':
                status=self.sec.SecItemDelete(query)
                if status not in (0,-25300):raise KeychainError('gmail_keychain_delete_'+str(status))
                return
            raw=json.dumps(value,separators=(',',':')).encode()
            if len(raw)>65536:raise KeychainError('gmail_record_too_large')
            data=self.cf.CFDataCreate(None,raw,len(raw));owned.append(data)
            attrs=self.dictionary([(self.constant('kSecValueData'),data)]);owned.append(attrs)
            status=self.sec.SecItemUpdate(query,attrs)
            if status==-25300:
                add=self.dictionary(pairs+[(self.constant('kSecValueData'),data),
                    (self.constant('kSecAttrAccessible'),self.constant('kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly'))]);owned.append(add)
                status=self.sec.SecItemAdd(add,None)
            if status:raise KeychainError('gmail_keychain_write_'+str(status))
        finally:
            for ptr in reversed(owned):
                if ptr:self.cf.CFRelease(ptr)

    def get(self,key):return self.perform(key,'read')
    def put(self,key,value):self.perform(key,'write',value)
    def delete(self,key):self.perform(key,'delete')
