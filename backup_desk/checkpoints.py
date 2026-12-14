"""Append-only durable hints; never substitute for a complete NAS read-back.

Each record is SHA-256 of one source extent. The part is fsynced BEFORE
committing a record. A short/torn journal or a legacy part is recoverable.
The project lock must be held by the caller.
"""
from __future__ import annotations
import os, struct, logging, time
from . import io_diag as diag

LOG=logging.getLogger(__name__)

MAGIC = b'BDCP0001'
HEADER = struct.Struct('>8sQqQ')
HASH_SIZE = 32


def write_all(f, data):
    view=memoryview(data)
    while view:
        started=time.monotonic()
        try: n=diag.call("handle.write", str(getattr(f,"name","?")), f.write, view)
        finally:
            elapsed=time.monotonic()-started
            if elapsed>=2: LOG.warning('Escritura almacenamiento: %.2f s (%s)',elapsed,getattr(f,'name','?'))
        if not n: raise OSError('Escritura incompleta')
        view=view[n:]


def flush(f):
    for name, operation in (('flush',f.flush),('fsync',lambda:os.fsync(f.fileno()))):
        started=time.monotonic()
        try: diag.call("handle."+name, str(getattr(f,"name","?")), operation)
        finally:
            elapsed=time.monotonic()-started
            if elapsed>=2: LOG.warning('%s almacenamiento: %.2f s (%s)',name,elapsed,getattr(f,'name','?'))


class Journal:
    def __init__(self, handle, size, mtime, span, plen):
        self.f=handle
        self.header=HEADER.pack(MAGIC,size,mtime,span)
        # Never allocate based on an untrusted file length or record count.
        max_count=min(plen,size)//span
        if plen>=size and size%span: max_count+=1
        handle.seek(0)
        if handle.read(HEADER.size)!=self.header:
            handle.seek(0); handle.truncate(0); write_all(handle,self.header); flush(handle)
        self.records=[]
        # Read in batches, not one 32-byte SMB read per extent. A torn final
        # record is discarded; a complete but invalid record is only a hint.
        available=max(0,os.fstat(handle.fileno()).st_size-HEADER.size)//HASH_SIZE
        remaining=min(max_count,available)
        while remaining:
            count=min(2048,remaining); data=bytearray()
            while len(data)<count*HASH_SIZE:
                b=handle.read(count*HASH_SIZE-len(data))
                if not b: break
                data.extend(b)
            whole=len(data)//HASH_SIZE
            self.records.extend(bytes(data[i*HASH_SIZE:(i+1)*HASH_SIZE]) for i in range(whole))
            remaining-=whole
            if whole<count: break
        length=HEADER.size+len(self.records)*HASH_SIZE
        if os.fstat(handle.fileno()).st_size!=length:
            handle.truncate(length); flush(handle)

    def commit(self,index,sha,part):
        # Existing matching hints need no extra SMB flush. A changed hint
        # discards later hints on disk; they can be rebuilt from the part.
        if index<len(self.records) and self.records[index]==sha: return
        if index>len(self.records): raise ValueError('Checkpoint no consecutivo')
        flush(part)
        pos=HEADER.size+index*HASH_SIZE
        self.f.seek(pos)
        if index<len(self.records): self.f.truncate(pos)
        write_all(self.f,sha); flush(self.f)
        self.records[index:]=[sha]
