#include <napi.h>
#include <windows.h>
#include <shlobj.h>
#include <ole2.h>
#include <string>
#include <vector>

// quirk: A drop target goes on reading the data object after DoDragDrop returns, and crashes if OLE is closed then
static void EnsureOle() {
  static bool started = false;
  if (!started) {
    OleInitialize(nullptr);
    started = true;
  }
}

static std::wstring WideFrom(const Napi::Value& value) {
  std::u16string s = value.As<Napi::String>().Utf16Value();
  return std::wstring(s.begin(), s.end());
}

static bool Exists(const std::wstring& path) {
  return GetFileAttributesW(path.c_str()) != INVALID_FILE_ATTRIBUTES;
}

class DropSource : public IDropSource {
  LONG ref_ = 1;
public:
  HRESULT STDMETHODCALLTYPE QueryInterface(REFIID riid, void** ppv) override {
    if (riid == IID_IUnknown || riid == IID_IDropSource) {
      *ppv = static_cast<IDropSource*>(this); AddRef(); return S_OK;
    }
    *ppv = nullptr; return E_NOINTERFACE;
  }
  ULONG STDMETHODCALLTYPE AddRef() override { return InterlockedIncrement(&ref_); }
  ULONG STDMETHODCALLTYPE Release() override {
    LONG r = InterlockedDecrement(&ref_); if (r == 0) delete this; return r;
  }
  HRESULT STDMETHODCALLTYPE QueryContinueDrag(BOOL escapePressed, DWORD keyState) override {
    if (escapePressed) return DRAGDROP_S_CANCEL;
    if (!(keyState & (MK_LBUTTON | MK_RBUTTON))) return DRAGDROP_S_DROP;
    return S_OK;
  }
  HRESULT STDMETHODCALLTYPE GiveFeedback(DWORD) override {
    return DRAGDROP_S_USEDEFAULTCURSORS;
  }
};

static const DWORD kPollMs = 25;

static const DWORD kStallLimitMs = 60000;

class ArrivingFileStream : public IStream {
  LONG ref_ = 1;
  std::wstring path_;
  std::wstring finished_;
  std::wstring done_;
  std::wstring failed_;
  HANDLE file_ = INVALID_HANDLE_VALUE;
  ULONGLONG position_ = 0;
  LONGLONG total_ = -1;

public:
  ArrivingFileStream(const std::wstring& path, const std::wstring& finished, LONGLONG total)
      : path_(path),
        finished_(finished),
        done_(path + L".done"),
        failed_(path + L".failed"),
        total_(total) {}

  ~ArrivingFileStream() {
    if (file_ != INVALID_HANDLE_VALUE) CloseHandle(file_);
  }

  HRESULT STDMETHODCALLTYPE QueryInterface(REFIID riid, void** ppv) override {
    if (riid == IID_IUnknown || riid == IID_IStream || riid == IID_ISequentialStream) {
      *ppv = static_cast<IStream*>(this); AddRef(); return S_OK;
    }
    *ppv = nullptr; return E_NOINTERFACE;
  }
  ULONG STDMETHODCALLTYPE AddRef() override { return InterlockedIncrement(&ref_); }
  ULONG STDMETHODCALLTYPE Release() override {
    LONG r = InterlockedDecrement(&ref_); if (r == 0) delete this; return r;
  }

  HRESULT STDMETHODCALLTYPE Read(void* buffer, ULONG wanted, ULONG* got) override {
    if (got) *got = 0;
    if (wanted == 0) return S_OK;

    DWORD waited = 0;
    for (;;) {
      if (!Open()) {
        if (Exists(failed_)) return E_FAIL;
        if (waited >= kStallLimitMs) return E_FAIL;
        Sleep(kPollMs);
        waited += kPollMs;
        continue;
      }

      LARGE_INTEGER at;
      at.QuadPart = static_cast<LONGLONG>(position_);
      if (!SetFilePointerEx(file_, at, nullptr, FILE_BEGIN)) return E_FAIL;

      DWORD read = 0;
      if (!ReadFile(file_, buffer, wanted, &read, nullptr)) return E_FAIL;
      if (read > 0) {
        position_ += read;
        if (got) *got = read;
        return S_OK;
      }

      if (total_ >= 0 && static_cast<LONGLONG>(position_) >= total_) return S_OK;
      if (Exists(done_)) return S_OK;
      if (Exists(failed_)) return E_FAIL;
      if (waited >= kStallLimitMs) return E_FAIL;
      Sleep(kPollMs);
      waited += kPollMs;
    }
  }

  HRESULT STDMETHODCALLTYPE Write(const void*, ULONG, ULONG*) override {
    return STG_E_ACCESSDENIED;
  }

  HRESULT STDMETHODCALLTYPE Seek(LARGE_INTEGER move, DWORD origin, ULARGE_INTEGER* now) override {
    LONGLONG target = 0;
    switch (origin) {
      case STREAM_SEEK_SET: target = move.QuadPart; break;
      case STREAM_SEEK_CUR: target = static_cast<LONGLONG>(position_) + move.QuadPart; break;
      case STREAM_SEEK_END:
        // quirk: A drop target may size a stream by seeking to its end
        if (total_ < 0) return E_NOTIMPL;
        target = total_ + move.QuadPart;
        break;
      default: return STG_E_INVALIDFUNCTION;
    }
    if (target < 0) return STG_E_INVALIDFUNCTION;
    position_ = static_cast<ULONGLONG>(target);
    if (now) now->QuadPart = position_;
    return S_OK;
  }

  HRESULT STDMETHODCALLTYPE SetSize(ULARGE_INTEGER) override { return STG_E_ACCESSDENIED; }

  // quirk: Several drop targets take the bytes by asking the stream to pour itself into one of their own
  HRESULT STDMETHODCALLTYPE CopyTo(IStream* into, ULARGE_INTEGER count, ULARGE_INTEGER* readOut,
                                   ULARGE_INTEGER* writtenOut) override {
    if (!into) return STG_E_INVALIDPOINTER;
    std::vector<char> buffer(1 << 16);
    ULONGLONG read = 0, written = 0;
    while (read < count.QuadPart) {
      ULONG wanted = static_cast<ULONG>(
          (count.QuadPart - read) < buffer.size() ? (count.QuadPart - read) : buffer.size());
      ULONG got = 0;
      HRESULT hr = Read(buffer.data(), wanted, &got);
      if (FAILED(hr)) return hr;
      if (got == 0) break;
      read += got;
      ULONG put = 0;
      hr = into->Write(buffer.data(), got, &put);
      if (FAILED(hr)) return hr;
      written += put;
    }
    if (readOut) readOut->QuadPart = read;
    if (writtenOut) writtenOut->QuadPart = written;
    return S_OK;
  }

  HRESULT STDMETHODCALLTYPE Commit(DWORD) override { return S_OK; }
  HRESULT STDMETHODCALLTYPE Revert() override { return S_OK; }
  HRESULT STDMETHODCALLTYPE LockRegion(ULARGE_INTEGER, ULARGE_INTEGER, DWORD) override {
    return STG_E_INVALIDFUNCTION;
  }
  HRESULT STDMETHODCALLTYPE UnlockRegion(ULARGE_INTEGER, ULARGE_INTEGER, DWORD) override {
    return STG_E_INVALIDFUNCTION;
  }

  HRESULT STDMETHODCALLTYPE Stat(STATSTG* out, DWORD flags) override {
    if (!out) return STG_E_INVALIDPOINTER;
    ZeroMemory(out, sizeof(STATSTG));
    out->type = STGTY_STREAM;
    out->cbSize.QuadPart = total_ >= 0 ? static_cast<ULONGLONG>(total_) : 0;
    if (!(flags & STATFLAG_NONAME)) {
      size_t bytes = (path_.size() + 1) * sizeof(wchar_t);
      out->pwcsName = static_cast<LPOLESTR>(CoTaskMemAlloc(bytes));
      if (out->pwcsName) memcpy(out->pwcsName, path_.c_str(), bytes);
    }
    return S_OK;
  }

  HRESULT STDMETHODCALLTYPE Clone(IStream** out) override {
    if (!out) return STG_E_INVALIDPOINTER;
    ArrivingFileStream* copy = new ArrivingFileStream(path_, finished_, total_);
    copy->position_ = position_;
    *out = copy;
    return S_OK;
  }

private:
  bool Open() {
    if (file_ != INVALID_HANDLE_VALUE) return true;
    // quirk: Windows opens a file being written only with FILE_SHARE_WRITE, and renames it only with FILE_SHARE_DELETE
    for (const std::wstring& where : {path_, finished_}) {
      if (where.empty()) continue;
      file_ = CreateFileW(where.c_str(), GENERIC_READ,
                          FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr,
                          OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
      if (file_ != INVALID_HANDLE_VALUE) return true;
    }
    return false;
  }
};

struct Held {
  FORMATETC format;
  STGMEDIUM medium;
};

// quirk: A drop target writes what it did back onto the data object, and takes a refused SetData for a failed drag
class DataObject : public IDataObject, public IDataObjectAsyncCapability {
  LONG ref_ = 1;
  std::vector<Held> held_;
  BOOL async_ = FALSE;
  BOOL running_ = FALSE;

public:
  ~DataObject() {
    for (Held& one : held_) ReleaseStgMedium(&one.medium);
  }

  void Add(UINT format, LONG index, DWORD tymed, STGMEDIUM medium) {
    Held one{};
    one.format.cfFormat = static_cast<CLIPFORMAT>(format);
    one.format.ptd = nullptr;
    one.format.dwAspect = DVASPECT_CONTENT;
    one.format.lindex = index;
    one.format.tymed = tymed;
    one.medium = medium;
    held_.push_back(one);
  }

  HRESULT STDMETHODCALLTYPE QueryInterface(REFIID riid, void** ppv) override {
    if (riid == IID_IUnknown || riid == IID_IDataObject) {
      *ppv = static_cast<IDataObject*>(this); AddRef(); return S_OK;
    }
    if (riid == IID_IDataObjectAsyncCapability) {
      *ppv = static_cast<IDataObjectAsyncCapability*>(this); AddRef(); return S_OK;
    }
    *ppv = nullptr; return E_NOINTERFACE;
  }
  ULONG STDMETHODCALLTYPE AddRef() override { return InterlockedIncrement(&ref_); }
  ULONG STDMETHODCALLTYPE Release() override {
    LONG r = InterlockedDecrement(&ref_); if (r == 0) delete this; return r;
  }

  HRESULT STDMETHODCALLTYPE GetData(FORMATETC* wanted, STGMEDIUM* out) override {
    if (!wanted || !out) return E_INVALIDARG;
    Held* found = Find(*wanted);
    if (!found) return DV_E_FORMATETC;
    ZeroMemory(out, sizeof(STGMEDIUM));

    if (found->medium.tymed == TYMED_HGLOBAL) {
      // quirk: A drop target frees the memory that GetData hands it
      SIZE_T size = GlobalSize(found->medium.hGlobal);
      HGLOBAL copy = GlobalAlloc(GHND, size);
      if (!copy) return E_OUTOFMEMORY;
      void* from = GlobalLock(found->medium.hGlobal);
      void* to = GlobalLock(copy);
      if (from && to) memcpy(to, from, size);
      GlobalUnlock(found->medium.hGlobal);
      GlobalUnlock(copy);
      out->tymed = TYMED_HGLOBAL;
      out->hGlobal = copy;
      return S_OK;
    }

    if (found->medium.tymed == TYMED_ISTREAM) {
      out->tymed = TYMED_ISTREAM;
      out->pstm = found->medium.pstm;
      if (out->pstm) out->pstm->AddRef();
      return S_OK;
    }

    return DV_E_TYMED;
  }

  HRESULT STDMETHODCALLTYPE GetDataHere(FORMATETC*, STGMEDIUM*) override { return E_NOTIMPL; }

  HRESULT STDMETHODCALLTYPE QueryGetData(FORMATETC* wanted) override {
    return (wanted && Find(*wanted)) ? S_OK : DV_E_FORMATETC;
  }

  HRESULT STDMETHODCALLTYPE GetCanonicalFormatEtc(FORMATETC*, FORMATETC* out) override {
    if (out) out->ptd = nullptr;
    return E_NOTIMPL;
  }

  HRESULT STDMETHODCALLTYPE SetData(FORMATETC* what, STGMEDIUM* medium, BOOL release) override {
    if (!what || !medium) return E_INVALIDARG;
    if (!release) return E_NOTIMPL;  // Would mean copying a medium of unknown shape.
    if (Held* existing = Find(*what)) {
      ReleaseStgMedium(&existing->medium);
      existing->medium = *medium;
      return S_OK;
    }
    Add(what->cfFormat, what->lindex, medium->tymed, *medium);
    return S_OK;
  }

  HRESULT STDMETHODCALLTYPE EnumFormatEtc(DWORD direction, IEnumFORMATETC** out) override {
    if (direction != DATADIR_GET) { if (out) *out = nullptr; return E_NOTIMPL; }
    std::vector<FORMATETC> formats;
    for (Held& one : held_) formats.push_back(one.format);
    return SHCreateStdEnumFmtEtc(static_cast<UINT>(formats.size()), formats.data(), out);
  }

  HRESULT STDMETHODCALLTYPE DAdvise(FORMATETC*, DWORD, IAdviseSink*, DWORD*) override {
    return OLE_E_ADVISENOTSUPPORTED;
  }
  HRESULT STDMETHODCALLTYPE DUnadvise(DWORD) override { return OLE_E_ADVISENOTSUPPORTED; }
  HRESULT STDMETHODCALLTYPE EnumDAdvise(IEnumSTATDATA**) override {
    return OLE_E_ADVISENOTSUPPORTED;
  }

  HRESULT STDMETHODCALLTYPE SetAsyncMode(BOOL on) override { async_ = on; return S_OK; }
  HRESULT STDMETHODCALLTYPE GetAsyncMode(BOOL* on) override {
    if (on) *on = async_;
    return S_OK;
  }
  HRESULT STDMETHODCALLTYPE StartOperation(IBindCtx*) override { running_ = TRUE; return S_OK; }
  HRESULT STDMETHODCALLTYPE InOperation(BOOL* running) override {
    if (running) *running = running_;
    return S_OK;
  }
  HRESULT STDMETHODCALLTYPE EndOperation(HRESULT, IBindCtx*, DWORD) override {
    running_ = FALSE;
    return S_OK;
  }

private:
  Held* Find(const FORMATETC& wanted) {
    for (Held& one : held_) {
      if (one.format.cfFormat == wanted.cfFormat && (wanted.tymed & one.format.tymed) &&
          one.format.lindex == wanted.lindex && one.format.dwAspect == wanted.dwAspect) {
        return &one;
      }
    }
    return nullptr;
  }
};

// quirk: CF_HDROP wants two nulls after its path
static HGLOBAL BuildHDrop(const std::wstring& path) {
  SIZE_T bytes = sizeof(DROPFILES) + (path.size() + 2) * sizeof(wchar_t);
  HGLOBAL h = GlobalAlloc(GHND, bytes);
  if (!h) return nullptr;
  auto* df = static_cast<DROPFILES*>(GlobalLock(h));
  df->pFiles = sizeof(DROPFILES);
  df->fWide = TRUE;
  auto* dst = reinterpret_cast<wchar_t*>(reinterpret_cast<BYTE*>(df) + sizeof(DROPFILES));
  memcpy(dst, path.c_str(), path.size() * sizeof(wchar_t));
  dst[path.size()] = L'\0';
  dst[path.size() + 1] = L'\0';
  GlobalUnlock(h);
  return h;
}

// quirk: Explorer asks whether to replace a zero-byte file when the descriptor gives no size
static HGLOBAL BuildDescriptor(const std::wstring& name, LONGLONG total) {
  HGLOBAL h = GlobalAlloc(GHND, sizeof(FILEGROUPDESCRIPTORW));
  if (!h) return nullptr;
  auto* group = static_cast<FILEGROUPDESCRIPTORW*>(GlobalLock(h));
  group->cItems = 1;
  FILEDESCRIPTORW& one = group->fgd[0];
  one.dwFlags = FD_ATTRIBUTES | FD_PROGRESSUI;
  one.dwFileAttributes = FILE_ATTRIBUTE_NORMAL;
  if (total >= 0) {
    one.dwFlags |= FD_FILESIZE;
    ULARGE_INTEGER size;
    size.QuadPart = static_cast<ULONGLONG>(total);
    one.nFileSizeLow = size.LowPart;
    one.nFileSizeHigh = size.HighPart;
  }
  wcsncpy_s(one.cFileName, MAX_PATH, name.c_str(), _TRUNCATE);
  GlobalUnlock(h);
  return h;
}

// quirk: The CFSTR_ macros give a narrow name unless the whole file is built as UNICODE
static const wchar_t* kFileDescriptorFormat = L"FileGroupDescriptorW";
static const wchar_t* kFileContentsFormat = L"FileContents";

static Napi::Value StartDrag(const Napi::CallbackInfo& info) {
  Napi::Env env = info.Env();
  if (info.Length() < 1 || !info[0].IsString()) return Napi::Boolean::New(env, false);

  std::wstring path = WideFrom(info[0]);
  EnsureOle();

  HGLOBAL hDrop = BuildHDrop(path);
  if (!hDrop) return Napi::Boolean::New(env, false);

  DataObject* data = new DataObject();
  STGMEDIUM medium{};
  medium.tymed = TYMED_HGLOBAL;
  medium.hGlobal = hDrop;
  data->Add(CF_HDROP, -1, TYMED_HGLOBAL, medium);

  // quirk: A drop target asks the file system about a path inside the drop, and a sleeping share answers in seconds
  data->SetAsyncMode(TRUE);

  DropSource* source = new DropSource();
  DWORD effect = 0;
  HRESULT hr = DoDragDrop(data, source, DROPEFFECT_COPY | DROPEFFECT_MOVE, &effect);
  data->Release();
  source->Release();

  return Napi::Boolean::New(env, hr == DRAGDROP_S_DROP);
}

// quirk: A drop target handed CF_HDROP copies whatever the file holds so far and reports success
static Napi::Value StartStreamedDrag(const Napi::CallbackInfo& info) {
  Napi::Env env = info.Env();
  if (info.Length() < 4 || !info[0].IsString() || !info[1].IsString() || !info[2].IsString() ||
      !info[3].IsNumber()) {
    return Napi::Boolean::New(env, false);
  }

  std::wstring path = WideFrom(info[0]);
  std::wstring finished = WideFrom(info[1]);
  std::wstring name = WideFrom(info[2]);
  LONGLONG total = static_cast<LONGLONG>(info[3].As<Napi::Number>().Int64Value());
  EnsureOle();

  HGLOBAL descriptor = BuildDescriptor(name, total);
  if (!descriptor) return Napi::Boolean::New(env, false);

  DataObject* data = new DataObject();

  STGMEDIUM described{};
  described.tymed = TYMED_HGLOBAL;
  described.hGlobal = descriptor;
  data->Add(RegisterClipboardFormatW(kFileDescriptorFormat), -1, TYMED_HGLOBAL, described);

  STGMEDIUM contents{};
  contents.tymed = TYMED_ISTREAM;
  contents.pstm = new ArrivingFileStream(path, finished, total);
  // quirk: FileContents is asked for by its place in the file group, where the other formats take -1
  data->Add(RegisterClipboardFormatW(kFileContentsFormat), 0, TYMED_ISTREAM, contents);

  // quirk: A drop target reads on its UI thread, with the mouse captured, unless the source turns async mode on
  data->SetAsyncMode(TRUE);

  DropSource* source = new DropSource();
  DWORD effect = 0;
  HRESULT hr = DoDragDrop(data, source, DROPEFFECT_COPY | DROPEFFECT_MOVE, &effect);
  data->Release();
  source->Release();

  return Napi::Boolean::New(env, hr == DRAGDROP_S_DROP);
}

static Napi::Object Init(Napi::Env env, Napi::Object exports) {
  exports.Set("startDrag", Napi::Function::New(env, StartDrag));
  exports.Set("startStreamedDrag", Napi::Function::New(env, StartStreamedDrag));
  return exports;
}

NODE_API_MODULE(drag, Init)
