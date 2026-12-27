// Keeps the test process's windows out of the way of whoever is at the Mac,
// and makes redraw counts in it independent of how busy that Mac is.
//
// This module sets two things for the test process. The second is one
// variable, AG_ASYNC_LAYOUTS, explained where it is set.
//
// The panel's tests open real windows, and until 26 Dec 2026 those stood on
// the screen in front of the person's work. This is linked into the test
// bundle alone and runs before the first test: each window is ordered in as
// before, then the window server is told to keep it under the desktop picture.
// Only the server is told, so the window's own `level` and `frame`, which
// tests read, stay what the app set. Opening and closing fades are off.
//
// DARK_ARMY_SHOW_TEST_WINDOWS=1 leaves the windows alone, to watch a test.
// Where the two window-server calls do not exist nothing changes.
#import <AppKit/AppKit.h>
#import <dlfcn.h>
#import <objc/runtime.h>
#import "QuietWindows.h"

typedef int (*MainConnection)(void);
typedef int (*SetLevel)(int connection, uint32_t window, int level);

static MainConnection mainConnection;
static SetLevel setLevel;

int quiet_windows_on(void) { return mainConnection != NULL && setLevel != NULL; }

static void sink(NSWindow *window) {
    if (window.windowNumber > 0) {
        setLevel(mainConnection(), (uint32_t)window.windowNumber,
                 CGWindowLevelForKey(kCGDesktopWindowLevelKey) - 1);
    }
}

/// `selector` as it was, with the window sunk straight after.
static void sinkAfter(SEL selector, id (^wrap)(IMP original)) {
    Method method = class_getInstanceMethod([NSWindow class], selector);
    if (method == NULL) { return; }
    IMP original = method_getImplementation(method);
    method_setImplementation(method, imp_implementationWithBlock(wrap(original)));
}

__attribute__((constructor)) static void quietWindows(void) {
    // SwiftUI builds each view type's comparison plan in the background and,
    // until it is ready, redraws the view on every update without asking
    // `==`; on a busy Mac it comes late and a redraw count fails for no fault
    // of the view. 0 builds it at once. Last argument 0: a value set outside
    // wins. Above the return below, so it holds while somebody watches.
    setenv("AG_ASYNC_LAYOUTS", "0", 0);
    if (getenv("DARK_ARMY_SHOW_TEST_WINDOWS") != NULL) { return; }
    mainConnection = (MainConnection)dlsym(RTLD_DEFAULT, "CGSMainConnectionID");
    setLevel = (SetLevel)dlsym(RTLD_DEFAULT, "CGSSetWindowLevel");
    if (!quiet_windows_on()) { return; }

    // AppKit orders some windows by its own ways (a popover, a toolbar's
    // window as it becomes main): every turn of the run loop, before it
    // draws, sinks whatever stands.
    CFRunLoopObserverRef every = CFRunLoopObserverCreateWithHandler(
        NULL, kCFRunLoopBeforeTimers | kCFRunLoopBeforeWaiting, true, -1,
        ^(CFRunLoopObserverRef observer, CFRunLoopActivity activity) {
            for (NSWindow *window in NSApp.windows) {
                if (window.visible) { sink(window); }
            }
        });
    CFRunLoopAddObserver(CFRunLoopGetMain(), every, kCFRunLoopCommonModes);

    for (NSString *name in @[@"orderFront:", @"orderBack:", @"makeKeyAndOrderFront:"]) {
        SEL selector = NSSelectorFromString(name);
        sinkAfter(selector, ^id(IMP original) {
            return ^(NSWindow *window, id sender) {
                window.animationBehavior = NSWindowAnimationBehaviorNone;
                ((void (*)(id, SEL, id))original)(window, selector, sender);
                sink(window);
            };
        });
    }
    sinkAfter(@selector(orderFrontRegardless), ^id(IMP original) {
        return ^(NSWindow *window) {
            window.animationBehavior = NSWindowAnimationBehaviorNone;
            ((void (*)(id, SEL))original)(window, @selector(orderFrontRegardless));
            sink(window);
        };
    });
    sinkAfter(@selector(orderWindow:relativeTo:), ^id(IMP original) {
        return ^(NSWindow *window, NSWindowOrderingMode mode, NSInteger other) {
            ((void (*)(id, SEL, NSWindowOrderingMode, NSInteger))original)(
                window, @selector(orderWindow:relativeTo:), mode, other);
            if (mode != NSWindowOut) { sink(window); }
        };
    });
    sinkAfter(@selector(setLevel:), ^id(IMP original) {
        return ^(NSWindow *window, NSWindowLevel level) {
            ((void (*)(id, SEL, NSWindowLevel))original)(window, @selector(setLevel:), level);
            sink(window);
        };
    });
}
