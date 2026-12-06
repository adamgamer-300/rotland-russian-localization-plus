"""Read/write Godot PCK v3 resource containers; does not compile or decompile code."""
from pathlib import Path
import struct,hashlib,os,json

def unpack_index(path):
 with Path(path).open('rb') as f:
  head=f.read(40)
  magic,ver,major,minor,patch,flags,base,directory=struct.unpack('<6I2Q',head)
  if magic!=0x43504447 or ver!=3 or flags!=2:raise ValueError('Unsupported or encrypted resource pack')
  f.seek(directory);count=struct.unpack('<I',f.read(4))[0];entries=[]
  for _ in range(count):
   size=struct.unpack('<I',f.read(4))[0];name=f.read(size).rstrip(b'\0').decode()
   offset,length=struct.unpack('<QQ',f.read(16));digest=f.read(16);flags=struct.unpack('<I',f.read(4))[0]
   if flags:raise ValueError('Unsupported resource flags: '+name)
   if name.startswith('/') or '..' in Path(name).parts:raise ValueError('Unsafe resource name')
   entries.append(dict(name=name,offset=offset+base,size=length,digest=digest))
  return (major,minor,patch),entries

def build(original,replacements,dest):
 version,entries=unpack_index(original)
 output=bytearray(112);meta=[];changed=[]
 with Path(original).open('rb') as f:
  for e in entries:
   f.seek(e['offset']);old=f.read(e['size'])
   if hashlib.md5(old).digest()!=e['digest']:raise ValueError('Corrupt original asset: '+e['name'])
   replacement=Path(replacements)/e['name']
   blob=replacement.read_bytes() if replacement.is_file() else old
   if blob!=old:changed.append(e['name'])
   output+=b'\0'*((-len(output))%16)
   meta.append((e['name'],len(output)-112,len(blob),hashlib.md5(blob).digest()))
   output+=blob
 # Include added assets (for example a bundled Cyrillic font), not only replacements.
 known={e['name'] for e in entries}
 for replacement in sorted(Path(replacements).rglob('*')):
  if not replacement.is_file():continue
  name=replacement.relative_to(replacements).as_posix()
  if name in known:continue
  if '..' in Path(name).parts or name.startswith('/'):raise ValueError('Unsafe resource name')
  blob=replacement.read_bytes();changed.append(name)
  output+=b'\0'*((-len(output))%16)
  meta.append((name,len(output)-112,len(blob),hashlib.md5(blob).digest()))
  output+=blob
 output+=b'\0'*((-len(output))%16)
 directory=len(output)
 output+=struct.pack('<I',len(meta))
 for name,offset,size,digest in meta:
  name_bytes=name.encode()+b'\0';name_bytes+=b'\0'*((-len(name_bytes))%4)
  output+=struct.pack('<I',len(name_bytes))+name_bytes+struct.pack('<QQ',offset,size)+digest+struct.pack('<I',0)
 output[:40]=struct.pack('<6I2Q',0x43504447,3,*version,2,112,directory)
 Path(dest).write_bytes(output)
 # Read the completed file independently and verify every asset.
 _,check=unpack_index(dest)
 assert len(check)==len(meta)
 original_digests={e['name']:e['digest'] for e in entries}
 with Path(dest).open('rb') as f:
  for e in check:
   f.seek(e['offset']);blob=f.read(e['size'])
   assert hashlib.md5(blob).digest()==e['digest'],e['name']
   if e['name'] not in changed:assert e['digest']==original_digests[e['name']],e['name']
 return dict(files=len(meta),changed=changed,unchanged=len(meta)-len(changed),sha256=hashlib.sha256(output).hexdigest())

