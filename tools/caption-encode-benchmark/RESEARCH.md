# Rendering options reviewed on 2026-12-21

The first change worth measuring is removing redundant picture encoding and
muxing after Episode Codex has chosen the final plates, dialogue, music,
captions, and watermark. The existing [historical-cut result](https://github.com/Busbar500kV/hidden-order-master/issues/4#issuecomment-7896260130)
measured roughly 15% lower finishing time on the same host. Both paths use
FFmpeg. This matrix tests whether a Rust launcher has an additional effect
while the FFmpeg binary, options, content, and output contract are fixed.

| Public project | Finding for this lab |
| --- | --- |
| [FFmpeg](https://github.com/FFmpeg/FFmpeg) and [FFmpeg-Builds](https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases) | Upstream published 9.1 in November. An update can be a separate version A/B. The chosen workflow comparison fixes the currently installed binary and existing libx264/libass settings. |
| [libass](https://github.com/libass/libass) | Both paths use the existing ASS renderer. Switching text engines adds uncertainty around glyphs, positions, outlines and fonts. |
| [anomalyco/flicks](https://github.com/anomalyco/flicks/blob/main/research/2026-10-30-fast-stack/transcoding.md) | Its October transcoding review compares native FFmpeg bindings and CLI use in Rust. Use direct subprocesses for the first measurement. Embedded libav would be a separate experiment if process overhead warrants it. |
| [PyAV](https://github.com/PyAV-Org/PyAV/releases), [rust-ffmpeg](https://github.com/zmwangx/rust-ffmpeg), [rsmpeg](https://github.com/larksuite/rsmpeg), and [video-rs](https://github.com/oddity-ai/video-rs) | These give callers varying levels of libav access. A binding swap alone provides no evidence that the same x264 render will get faster. It would also have to preserve FFmpeg's filtering, stream-clock and mux behavior. |
| [fframes](https://github.com/dmtrkovalenko/fframes) and [recent comparison](https://voyager.so/blog/fframes-vs-remotion) | fframes is a popular Rust scene renderer. Its December comparison used a short generated title card against Remotion, a different workload from a locked documentary cut. It is a candidate for an independently selected graphics task. |
| [Remotion](https://github.com/remotion-dev/remotion/releases) and [HyperFrames](https://github.com/heygen-com/hyperframes/releases) | Active browser-based systems. HyperFrames' recent optimizations scope frame extraction and reuse work across capture chunks. That principle is useful for optional graphics-heavy scenes, where a browser renderer would have a separate workload and QA contract. |
| [GStreamer Editing Services](https://github.com/GStreamer/gstreamer/blob/main/subprojects/gst-editing-services/docs/hardware-acceleration.md) and [MLT](https://www.mltframework.org/) | Timeline and hardware-compositing alternatives. GES describes keeping GPU-compatible frames on device. Benefiting from that would require a compatible GPU, filters, codec and driver throughout the graph. |
| [MoviePy](https://github.com/Zulko/moviepy) | A popular Python composition API. Its frame-oriented workload can be useful for finding a true Python pixel-processing hotspot. This test uses workflows already handled by FFmpeg stages. |
| [Deckard FFmpeg](https://github.com/timsoret/deckard-ffmpeg) | Its published performance focus is cold open, AV1 scrubbing and ProRes playback. Those claims do not establish H.264/ASS finishing speed on this workload. |

Run serially at first, check free memory and disk, and inspect actual device
access as the lab user before considering hardware acceleration. An encoder
name in `ffmpeg -encoders` does not establish that the device can initialize.
Hardware encoding is its own speed, size and quality experiment when a device
is confirmed. Preserve the separate Short and Documentary compositions.
