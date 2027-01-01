// Runs a page in Safari's engine without showing a window, so `slim.py test` can use it in place of Chrome (macOS only):
//   swiftc -O tests/webkit.swift -o webkit_runner && python3 slim.py test GAME --chrome ./webkit_runner
import AppKit
import WebKit

let app = NSApplication.shared
app.setActivationPolicy(.prohibited)  // no Dock icon and no focus
var size = NSSize(width: 1152, height: 748)
for argument in CommandLine.arguments where argument.hasPrefix("--window-size=") {
    let numbers = argument.dropFirst(14).split(separator: ",").compactMap { Double($0) }
    if numbers.count == 2 { size = NSSize(width: numbers[0], height: numbers[1]) }
}
let settings = WKWebViewConfiguration()
settings.websiteDataStore = .nonPersistent()
settings.mediaTypesRequiringUserActionForPlayback = []
settings.preferences.inactiveSchedulingPolicy = .none
let view = WKWebView(frame: NSRect(origin: .zero, size: size), configuration: settings)
// WebKit stops pages it thinks nobody can see. This private switch turns that off.
let detection = NSSelectorFromString("_setWindowOcclusionDetectionEnabled:")
if view.responds(to: detection) {
    typealias Setter = @convention(c) (AnyObject, Selector, Bool) -> Void
    unsafeBitCast(view.method(for: detection), to: Setter.self)(view, detection, false)
}
// WebKit only draws pages that belong to a window. This one is see-through, far off the screen and ignores the mouse.
let window = NSWindow(contentRect: NSRect(x: -20000, y: -20000, width: size.width, height: size.height),
                      styleMask: .borderless, backing: .buffered, defer: false)
window.alphaValue = 0.01
window.ignoresMouseEvents = true
window.contentView = view
window.orderBack(nil)
view.load(URLRequest(url: URL(string: CommandLine.arguments.last!)!))
app.run()
