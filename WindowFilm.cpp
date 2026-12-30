// Window-only recording for a foreground, fixture-only QA session. No audio or display capture.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <dwmapi.h>
#pragma comment(lib,"dwmapi.lib")
#include <d3d11_4.h>
#include <dxgi.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <winrt/base.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Foundation.Collections.h>
#include <winrt/Windows.Graphics.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <winrt/Windows.Media.Core.h>
#include <winrt/Windows.Media.Transcoding.h>
#include <winrt/Windows.Media.MediaProperties.h>
#include <winrt/Windows.Storage.h>
#include <winrt/Windows.Storage.Streams.h>
#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <iostream>
#include <memory>
#include <mutex>
#include <string>
#include <thread>

using namespace winrt;
using namespace winrt::Windows::Foundation;
using namespace winrt::Windows::Graphics::Capture;
using namespace winrt::Windows::Graphics::DirectX;
using namespace winrt::Windows::Graphics::DirectX::Direct3D11;
using namespace winrt::Windows::Media::Core;
using namespace winrt::Windows::Media::MediaProperties;
using namespace winrt::Windows::Media::Transcoding;
using namespace winrt::Windows::Storage;
using namespace std::chrono_literals;
using Clock=std::chrono::steady_clock;
using Dur=std::chrono::duration<int64_t,std::ratio<1,10000000>>;
using Surface=IDirect3DSurface;
using Access=::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess;
static constexpr int ms=10000;
static constexpr unsigned pixels=1920*1080;
#ifdef FILM_TEST
static constexpr int duration=8900;
#else
static constexpr int duration=24000;
#endif

struct Result {
    int width=0, height=0, samples=0, captured=0, replaced=0, idle=0, skipped=0, elapsed=0, reason=0;
};
struct Feed {
    std::mutex guard;
    std::condition_variable cv;
    HWND window{};
    DWORD pid=0;
    int rate=0;
    int64_t origin=-1, last=-1, readyAt=-1;
    Clock::time_point start{}, epoch{};
    bool done=false,armed=false;
    Result info;
    com_ptr<ID3D11Device> gpu;
    com_ptr<ID3D11DeviceContext> context;
    IDirect3DDevice device{nullptr};
    Surface ready{nullptr}, previous{nullptr};

    void setup(HWND w, DWORD p, int fps) {
        window=w; pid=p; rate=fps;
        auto flags=D3D11_CREATE_DEVICE_BGRA_SUPPORT;
        auto hr=D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,flags,nullptr,0,D3D11_SDK_VERSION,
            gpu.put(),nullptr,context.put());
#ifdef FILM_TEST
        if(FAILED(hr)) {
            gpu=nullptr; context=nullptr;
            hr=D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_WARP,nullptr,flags,nullptr,0,D3D11_SDK_VERSION,
                gpu.put(),nullptr,context.put());
        }
#endif
        check_hresult(hr);
        auto mt=context.as<ID3D11Multithread>();
        mt->SetMultithreadProtected(TRUE);
        com_ptr<::IInspectable> bridge;
        check_hresult(CreateDirect3D11DeviceFromDXGIDevice(gpu.as<IDXGIDevice>().get(),bridge.put()));
        device=bridge.as<IDirect3DDevice>();
    }
    bool owns() const {
        DWORD id=0;
        return window && pid && GetWindowThreadProcessId(window,&id) && id==pid && IsWindowVisible(window)
            && !IsIconic(window) && GetAncestor(window,GA_ROOT)==window;
    }
    void end(int reason) {
        std::lock_guard lock(guard);
        if(!done) {done=true;info.reason=reason;}
        cv.notify_all();
    }
    void onFrame(Direct3D11CaptureFramePool const& pool) {
        {std::lock_guard lock(guard); if(done)return;}
        auto frame=pool.TryGetNextFrame();
        if(!frame)return;
        if(!owns()){end(2);return;}
        auto t=frame.SystemRelativeTime().count();
        auto size=frame.ContentSize();
        int w=info.width,h=info.height;
        if((size.Width&~1)!=w || (size.Height&~1)!=h){end(3);return;}
        {
            std::lock_guard lock(guard);
            if(done || !armed)return;
            ++info.captured;
            if(origin<0){origin=t;epoch=Clock::now();}
            if(t-origin>duration*ms){done=true;cv.notify_all();return;}
            if(readyAt>=0 && t-origin-readyAt < (rate==60 ? 14 : 30)*ms){++info.skipped;return;}
        }
        auto texture=frame.Surface().as<Access>();
        com_ptr<ID3D11Texture2D> src,dest;
        check_hresult(texture->GetInterface(__uuidof(ID3D11Texture2D),src.put_void()));
        D3D11_TEXTURE2D_DESC desc{};
        src->GetDesc(&desc);
        if(desc.Width<(unsigned)w || desc.Height<(unsigned)h || desc.Format!=DXGI_FORMAT_B8G8R8A8_UNORM){end(4);return;}
        desc.Width=w;desc.Height=h;
        desc.BindFlags=D3D11_BIND_RENDER_TARGET|D3D11_BIND_SHADER_RESOURCE;
        desc.MiscFlags=0;desc.CPUAccessFlags=0;desc.Usage=D3D11_USAGE_DEFAULT;
        check_hresult(gpu->CreateTexture2D(&desc,nullptr,dest.put()));
        D3D11_BOX area{0,0,0,(UINT)w,(UINT)h,1};
        context->CopySubresourceRegion(dest.get(),0,0,0,0,src.get(),0,&area);
        frame.Close();
        com_ptr<::IInspectable> access;
        check_hresult(CreateDirect3D11SurfaceFromDXGISurface(dest.as<IDXGISurface>().get(),access.put()));
        Surface result=access.as<Surface>();
        std::lock_guard lock(guard);
        if(done || t-origin<=last || t-origin<=readyAt)return;
        if(ready)++info.replaced;
        ready=result;
        readyAt=t-origin;
        cv.notify_one();
    }
    MediaStreamSample sample() {
        Surface input{nullptr}; int64_t at=0;
        {
            std::unique_lock lock(guard);
            if(!armed){armed=true;start=Clock::now();}
            for(;;) {
                if(done)return nullptr;
                if(!owns()) {done=true;info.reason=2;return nullptr;}
                auto now=Clock::now();
                if(origin<0 && now-start>6s) {done=true;info.reason=5;return nullptr;}
                if(ready) {input=ready; at=readyAt;ready=nullptr;break;}
                if(origin>=0 && previous) {
                    auto wall=std::chrono::duration_cast<Dur>(now-epoch).count();
                    if(wall>=duration*ms){done=true;return nullptr;}
                    // Keep the timing of a static scene if the compositor has no new frame.
                    if(wall-last>=350*ms) { at=wall;input=previous;++info.idle;break; }
                }
                cv.wait_for(lock,60ms);
            }
            if(last>=0 && at<=last){done=true;info.reason=6;return nullptr;}
            if(last<0 && at>0) at=0;
            last=at;previous=input;++info.samples;info.elapsed=(int)(at/ms);
        }
        auto sample=MediaStreamSample::CreateFromDirect3D11Surface(input,TimeSpan(at));
        sample.Duration(TimeSpan(10000000/rate));
        return sample;
    }
};

static Result run(HWND w,DWORD pid,int fps,std::wstring const& folder,std::wstring const& name) {
    if(!GraphicsCaptureSession::IsSupported())throw hresult_error(E_NOTIMPL);
    auto feed=std::make_shared<Feed>();
    feed->setup(w,pid,fps);
    if(!feed->owns())throw hresult_error(E_ACCESSDENIED);
    GraphicsCaptureItem item{nullptr};
    auto interop=get_activation_factory<GraphicsCaptureItem,IGraphicsCaptureItemInterop>();
    check_hresult(interop->CreateForWindow(w,guid_of<GraphicsCaptureItem>(),put_abi(item)));
    const auto size=item.Size();
    RECT visible{};
    const bool visibleBounds=SUCCEEDED(DwmGetWindowAttribute(w,DWMWA_EXTENDED_FRAME_BOUNDS,&visible,sizeof visible));
    const int width=(visibleBounds?visible.right-visible.left:size.Width)&~1;
    const int height=(visibleBounds?visible.bottom-visible.top:size.Height)&~1;
    if(width<300 || height<200 || width>2560 || height>1600 || (unsigned)(width*height)>pixels)
        throw hresult_error(E_INVALIDARG);
    feed->info.width=width;feed->info.height=height;
    auto pool=Direct3D11CaptureFramePool::CreateFreeThreaded(feed->device,
        DirectXPixelFormat::B8G8R8A8UIntNormalized,3,size);
    auto capture=pool.CreateCaptureSession(item);
    auto video=VideoEncodingProperties::CreateUncompressed(MediaEncodingSubtypes::Bgra8(),width,height);
    video.FrameRate().Numerator(fps);video.FrameRate().Denominator(1);
    VideoStreamDescriptor streamDescriptor(video);
    MediaStreamSource src(streamDescriptor);
    src.BufferTime(TimeSpan(0));
    MediaEncodingProfile encoder;
    ContainerEncodingProperties container;
    container.Subtype(L"9ba876f1-419f-4b77-a1e0-35959d9d4004");encoder.Container(container);
    VideoEncodingProperties vp;vp.Subtype(L"H264");encoder.Video(vp);
    auto target=encoder.Video();
    target.Width(width);target.Height(height);
    target.Bitrate(fps==60?11000000:7500000);
    target.FrameRate().Numerator(fps);target.FrameRate().Denominator(1);
    target.PixelAspectRatio().Numerator(1);target.PixelAspectRatio().Denominator(1);
    auto start=src.Starting([](auto const&,MediaStreamSourceStartingEventArgs const& e) {
        try {e.Request().SetActualStartPosition(TimeSpan(0));} catch(...) {}
    });
    auto request=src.SampleRequested([feed](auto const&,MediaStreamSourceSampleRequestedEventArgs const& e){
        try {e.Request().Sample(feed->sample());}
        catch(...) {
            auto hr=to_hresult();feed->end(hr.value);
            try {e.Request().Sample(nullptr);}catch(...){}
        }
    });
    auto stop=item.Closed([feed](auto const&,auto const&){feed->end(8);});
    auto handler=pool.FrameArrived([feed](Direct3D11CaptureFramePool const& sender,auto const&){
        try {feed->onFrame(sender);} catch(...) { auto hr=to_hresult();feed->end(hr.value);}
    });
    auto close=[&]{
        feed->end(0);
        try {pool.FrameArrived(handler);}catch(...){}
        try {item.Closed(stop);}catch(...){}
        try {capture.Close();}catch(...){}
        try {pool.Close();}catch(...){}
        try {src.Starting(start);}catch(...){}
        try {src.SampleRequested(request);}catch(...){}
    };
    try {
        MediaTranscoder transcoder;
        transcoder.HardwareAccelerationEnabled(true);
        auto dir=StorageFolder::GetFolderFromPathAsync(hstring(folder)).get();
        auto file=dir.CreateFileAsync(hstring(name),CreationCollisionOption::FailIfExists).get();
        auto out=file.OpenAsync(FileAccessMode::ReadWrite).get();
        feed->start=Clock::now();
        capture.StartCapture();
        std::this_thread::sleep_for(100ms);
        auto prepared=transcoder.PrepareMediaStreamSourceTranscodeAsync(src,out,encoder).get();
        if(!prepared.CanTranscode())throw hresult_error(E_NOTIMPL);
        auto action=prepared.TranscodeAsync();
        const auto limit=Clock::now()+std::chrono::milliseconds(duration)+12s;
        while(action.Status()==winrt::Windows::Foundation::AsyncStatus::Started && Clock::now()<limit)std::this_thread::sleep_for(120ms);
        if(action.Status()==winrt::Windows::Foundation::AsyncStatus::Started){
            feed->end(10);
            action.Cancel();
            throw hresult_error(HRESULT_FROM_WIN32(ERROR_TIMEOUT));
        }
        action.get();
        out.FlushAsync().get();
        out.Close();
    } catch(...) {
        close();
#ifdef FILM_TEST
        std::cerr<<"phase: samples "<<feed->info.samples<<" captured "<<feed->info.captured
            <<" replaced "<<feed->info.replaced<<" reason "<<feed->info.reason<<" size "<<width<<" "<<height<<" duration "<<feed->info.elapsed<<std::endl;
#endif
        throw;
    }
    close();
    std::lock_guard lock(feed->guard);
    return feed->info;
}

#ifdef FILM_TEST
static LRESULT CALLBACK TestWindow(HWND w,UINT msg,WPARAM wp,LPARAM lp) {
    if(msg==WM_TIMER) {InvalidateRect(w,nullptr,FALSE);return 0;}
    if(msg==WM_PAINT) {
        PAINTSTRUCT ps{};
        auto visible=BeginPaint(w,&ps);
        RECT rect{};
        GetClientRect(w,&rect);
        auto dc=CreateCompatibleDC(visible);
        auto pixels=CreateCompatibleBitmap(visible,rect.right,rect.bottom);
        auto original=SelectObject(dc,pixels);
        HBRUSH bg=CreateSolidBrush(RGB(238,244,251));
        FillRect(dc,&rect,bg);DeleteObject(bg);
        int x=20+(int)((GetTickCount64()/3)%650);
        RECT panel{25,25,rect.right-25,100};
        auto blue=CreateSolidBrush(RGB(5,128,211));
        FillRect(dc,&panel,blue);DeleteObject(blue);
        auto red=CreateSolidBrush(RGB(230,81,73));
        RECT moving{x,172,x+62,235};
        FillRect(dc,&moving,red);DeleteObject(red);
        BitBlt(visible,0,0,rect.right,rect.bottom,dc,0,0,SRCCOPY);
        SelectObject(dc,original);
        DeleteObject(pixels);DeleteDC(dc);
        EndPaint(w,&ps);
        return 0;
    }
    if(msg==WM_DESTROY) {PostQuitMessage(0);return 0;}
    return DefWindowProcW(w,msg,wp,lp);
}
int wmain(int argc, wchar_t **argv) {
    if(!SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32))return 1;
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    std::atomic<HWND> handle=nullptr;
    auto painter=std::thread([&]{
        WNDCLASSW type{};
        type.hInstance=GetModuleHandleW(nullptr);type.lpszClassName=L"OfflineQA";
        type.lpfnWndProc=TestWindow;
        RegisterClassW(&type);
        auto window=CreateWindowW(type.lpszClassName,L"Synthetic motion",WS_OVERLAPPEDWINDOW|WS_VISIBLE,
            0,0,800,540,nullptr,nullptr,type.hInstance,nullptr);
        if(!window)return;
        SetTimer(window,1,16,nullptr);
        handle=window;
        MSG msg;
        while(GetMessageW(&msg,nullptr,0,0)>0) {TranslateMessage(&msg);DispatchMessageW(&msg);}
    });
    int rc=0;
    for(int i=0;i<80 && !handle.load();i++)Sleep(60);
    try {
        winrt::init_apartment();
        std::wcout<<L"Window API "<<GraphicsCaptureSession::IsSupported()<<std::endl;
        wchar_t temp[4096];
        if(!GetEnvironmentVariableW(L"RUNNER_TEMP",temp,4096) || !handle.load())throw hresult_error(E_UNEXPECTED);
        if(argc==2 && !wcscmp(argv[1],L"--simulate-cut")) {
            // Crash the synthetic host, never its parent, with a video stream still open.
            std::thread([](){Sleep(6550);ExitProcess(74);}).detach();
            run(handle.load(),GetCurrentProcessId(),30,temp,L"Telegram-demo-A-20000101000000000.mp4.part");
            return 5;
        }
        for(int speed:{30,60}) {
            auto result=run(handle.load(),GetCurrentProcessId(),speed,temp,L"test"+std::to_wstring(speed)+L".mp4");
            std::cout<<"speed "<<speed<<" size "<<result.width<<" "<<result.height<<" samples "<<result.samples
                <<" captured "<<result.captured<<" replaced "<<result.replaced<<" idle "<<result.idle<<" skipped "
                <<result.skipped<<" duration "<<result.elapsed<<" reason "<<result.reason<<std::endl;
            if(result.elapsed<3600 || result.samples<12 || result.reason || result.captured<12) rc=2;
        }
    } catch(hresult_error const& e){
        std::wcerr<<L"Capture unavailable "<<std::hex<<e.code().value<<L" "<<e.message().c_str()<<std::endl;
        rc=3;
    } catch(...) {rc=4;}
    if(handle.load())PostMessageW(handle.load(),WM_CLOSE,0,0);
    painter.join();return rc;
}
#else
// The fixture starter alone spawns the checked child. There is deliberately no command
// line for choosing a window, a desktop, a process, or an output path.
extern "C" __declspec(dllexport) HRESULT __stdcall CaptureFixture(HWND w,DWORD pid,int fps,int version,ULONGLONG stamp,Result* result) noexcept {
    try {
        if(!result || !w || !pid || (fps!=30 && fps!=60) || (version!=0 && version!=1) ||
           stamp<10000000000000000ULL || stamp>99999999999999999ULL)return E_INVALIDARG;
        DWORD id=0;
        if(!GetWindowThreadProcessId(w,&id) || id!=pid)return E_ACCESSDENIED;
        wchar_t file[4096]{}, path[4096]{};
        auto n=GetModuleFileNameW(nullptr,file,4096);
        if(!n || n>=4095)return E_ACCESSDENIED;
        std::wstring self(file),dir=self.substr(0,self.find_last_of(L'\\'));
        if(_wcsicmp((dir+L"\\Demo2.exe").c_str(),file))return E_ACCESSDENIED;
        DWORD len=4096;
        winrt::handle owned(OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION|SYNCHRONIZE,FALSE,pid));
        if(!owned || !QueryFullProcessImageNameW(owned.get(),0,path,&len))return E_ACCESSDENIED;
        if(_wcsicmp((dir+L"\\DemoRuntime2\\Telegram-windows-x86_64\\Telegram.exe").c_str(),path))return E_ACCESSDENIED;
        if(GetForegroundWindow()!=w || WaitForSingleObject(owned.get(),0)!=WAIT_TIMEOUT)return E_ACCESSDENIED;
        init_apartment(apartment_type::multi_threaded);
        auto name=std::wstring(version==0?L"Telegram-demo-A-":L"Telegram-demo-B-")+std::to_wstring(stamp)+L".mp4.part";
        *result=run(w,pid,fps,dir,name);
        return (result->samples>=10 && result->elapsed>=2000)?S_OK:S_FALSE;
    } catch(...) {return to_hresult();}
}
#endif
