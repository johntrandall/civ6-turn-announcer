// Civ VI Turn Announcer: the app's own executable (macOS). Compiled when the app is installed (--install-app).
//
// It does two things:
//   1. shows the menu bar item and its menu (volume, a switch for each kind of alert, Speak for all players,
//      a test alert, Start at login, About, Quit);
//   2. starts the program that follows the game (Contents/Resources/launch.sh) and stays as its parent.
//
// Why this is not done in Python: from macOS 26, a menu bar item made by a "framework" build of Python
// (Homebrew's and python.org's) is never drawn. The process runs and nothing is logged; the icon is just
// not there. An executable of the app's own is drawn, and macOS lists the item under the app's name.
//
// The two halves share one small file, ~/.config/civ6-turn-announcer/menu.ini: this side writes what is
// chosen in the menu, the other side reads it within a quarter of a second. Everything else this side
// needs, it asks the command for (--menu-state, --start-at-login, --test).

#import <Cocoa/Cocoa.h>

static NSString *const kHomepage = @"https://github.com/johntrandall/civ6-turn-announcer";

@interface Announcer : NSObject <NSApplicationDelegate>
@property NSStatusItem *statusItem;
@property NSTask *engine;
@property NSString *command;                    // the civ6-turn-announcer command, from Info.plist
@property double volume;                         // percent, 1 to 100
@property NSMutableDictionary<NSString *, NSNumber *> *kinds;  // "new-turn" -> on?
@property NSArray<NSString *> *kindOrder;
@property BOOL allPlayers;                       // one Mac speaking for the whole room
@property NSMenuItem *volumeTitle;
@property BOOL quitting;
@end

@implementation Announcer

// --- talking to the command ------------------------------------------------------------------------

- (NSString *)run:(NSArray<NSString *> *)arguments status:(int *)status {
    NSTask *task = [[NSTask alloc] init];
    task.executableURL = [NSURL fileURLWithPath:self.command];
    task.arguments = arguments;
    NSPipe *pipe = [NSPipe pipe];
    task.standardOutput = pipe;
    task.standardError = [NSFileHandle fileHandleWithNullDevice];
    NSError *error = nil;
    if (![task launchAndReturnError:&error]) {
        if (status) *status = -1;
        return @"";
    }
    NSData *data = [[pipe fileHandleForReading] readDataToEndOfFile];
    [task waitUntilExit];
    if (status) *status = task.terminationStatus;
    return [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding] ?: @"";
}

- (NSDictionary<NSString *, NSString *> *)state {
    NSMutableDictionary *state = [NSMutableDictionary dictionary];
    for (NSString *line in [[self run:@[@"--menu-state"] status:NULL] componentsSeparatedByString:@"\n"]) {
        NSRange equals = [line rangeOfString:@"="];
        if (equals.location != NSNotFound) {
            state[[line substringToIndex:equals.location]] = [line substringFromIndex:equals.location + 1];
        }
    }
    return state;
}

- (void)saveChoices {
    NSMutableString *text = [NSMutableString stringWithString:
        @"# Chosen in the civ6-turn-announcer menu bar item. The program rewrites this file.\n[menu]\n"];
    [text appendFormat:@"volume = %ld\n", lround(self.volume)];
    for (NSString *kind in @[@"new-turn", @"two-left", @"one-left", @"only-you"]) {
        NSNumber *on = self.kinds[kind];
        [text appendFormat:@"%@ = %@\n", kind, (on == nil || on.boolValue) ? @"yes" : @"no"];
    }
    [text appendFormat:@"all-players = %@\n", self.allPlayers ? @"yes" : @"no"];
    NSString *folder = [NSHomeDirectory() stringByAppendingPathComponent:@".config/civ6-turn-announcer"];
    [[NSFileManager defaultManager] createDirectoryAtPath:folder withIntermediateDirectories:YES attributes:nil error:nil];
    [text writeToFile:[folder stringByAppendingPathComponent:@"menu.ini"] atomically:YES encoding:NSUTF8StringEncoding error:nil];
}

// --- the menu --------------------------------------------------------------------------------------

- (NSMenuItem *)add:(NSString *)title to:(NSMenu *)menu action:(SEL)action {
    NSMenuItem *item = [[NSMenuItem alloc] initWithTitle:title action:action keyEquivalent:@""];
    item.target = action ? self : nil;
    item.enabled = action != NULL;
    [menu addItem:item];
    return item;
}

- (NSString *)volumeText {
    return [NSString stringWithFormat:@"Volume: %ld%%", lround(self.volume)];
}

- (void)buildMenu {
    NSDictionary<NSString *, NSString *> *state = [self state];
    self.volume = state[@"volume"] ? MIN(100, MAX(1, state[@"volume"].doubleValue)) : 100;
    NSDictionary *titles = @{@"new-turn": @"New turn", @"two-left": @"Two players left",
                             @"one-left": @"One player left", @"only-you": @"Only you are left"};
    // Only the kinds that can be said are shown. Speaking for all players never says "Only you are left";
    // "One player left" is only said then, or with the everyone option.
    BOOL everyone = [state[@"everyone"] isEqualToString:@"yes"];
    self.allPlayers = [state[@"all-players"] isEqualToString:@"yes"];
    if (self.allPlayers) self.kindOrder = @[@"new-turn", @"two-left", @"one-left"];
    else if (everyone) self.kindOrder = @[@"new-turn", @"two-left", @"one-left", @"only-you"];
    else self.kindOrder = @[@"new-turn", @"two-left", @"only-you"];
    self.kinds = [NSMutableDictionary dictionary];
    for (NSString *kind in titles) self.kinds[kind] = @(![state[kind] isEqualToString:@"no"]);

    NSMenu *menu = [[NSMenu alloc] init];
    menu.autoenablesItems = NO;
    NSString *version = [[NSBundle mainBundle] objectForInfoDictionaryKey:@"CFBundleShortVersionString"] ?: @"";
    [self add:[NSString stringWithFormat:@"Civ VI Turn Announcer %@", version] to:menu action:NULL];
    [menu addItem:[NSMenuItem separatorItem]];

    self.volumeTitle = [self add:[self volumeText] to:menu action:NULL];
    NSSlider *slider = [NSSlider sliderWithValue:self.volume minValue:1 maxValue:100 target:self action:@selector(volumeChanged:)];
    slider.continuous = YES;
    slider.frame = NSMakeRect(20, 4, 200, 22);
    NSView *holder = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, 240, 30)];
    [holder addSubview:slider];
    NSMenuItem *sliderItem = [[NSMenuItem alloc] initWithTitle:@"Volume slider" action:NULL keyEquivalent:@""];
    sliderItem.view = holder;
    [menu addItem:sliderItem];
    [menu addItem:[NSMenuItem separatorItem]];

    [self add:@"Say when" to:menu action:NULL];
    for (NSString *kind in self.kindOrder) {
        NSMenuItem *item = [self add:titles[kind] to:menu action:@selector(kindClicked:)];
        item.representedObject = kind;
        item.state = self.kinds[kind].boolValue ? NSControlStateValueOn : NSControlStateValueOff;
    }
    NSMenuItem *room = [self add:@"Speak for all players" to:menu action:@selector(allPlayersClicked:)];
    room.state = self.allPlayers ? NSControlStateValueOn : NSControlStateValueOff;
    room.toolTip = @"For one Mac that the whole room hears: every alert names the players, and none says \"you\".";
    [menu addItem:[NSMenuItem separatorItem]];
    [self add:@"Play a test alert" to:menu action:@selector(testClicked:)];
    [menu addItem:[NSMenuItem separatorItem]];

    NSString *login = state[@"start-at-login"] ?: @"off";
    if ([login isEqualToString:@"computer"]) {
        [self add:@"Start at login (set for this Mac)" to:menu action:NULL].state = NSControlStateValueOn;
    } else {
        [self add:@"Start at login" to:menu action:@selector(loginClicked:)].state =
            [login isEqualToString:@"on"] ? NSControlStateValueOn : NSControlStateValueOff;
    }
    [self add:@"About Civ VI Turn Announcer" to:menu action:@selector(aboutClicked:)];
    [self add:@"Quit Civ VI Turn Announcer" to:menu action:@selector(quitClicked:)];
    self.statusItem.menu = menu;
}

- (void)volumeChanged:(NSSlider *)slider {
    self.volume = MIN(100, MAX(1, round(slider.doubleValue)));
    self.volumeTitle.title = [self volumeText];
    [self saveChoices];
}

- (void)kindClicked:(NSMenuItem *)item {
    NSString *kind = item.representedObject;
    BOOL on = !self.kinds[kind].boolValue;
    self.kinds[kind] = @(on);
    item.state = on ? NSControlStateValueOn : NSControlStateValueOff;
    [self saveChoices];
}

- (void)allPlayersClicked:(NSMenuItem *)item {
    self.allPlayers = !self.allPlayers;
    [self saveChoices];
    [self buildMenu];  // the kinds of alert that can be said change with it
}

- (void)testClicked:(id)sender {
    NSTask *task = [[NSTask alloc] init];
    task.executableURL = [NSURL fileURLWithPath:self.command];
    task.arguments = @[@"--test"];
    task.standardOutput = [NSFileHandle fileHandleWithNullDevice];
    task.standardError = [NSFileHandle fileHandleWithNullDevice];
    [task launchAndReturnError:nil];
}

- (void)loginClicked:(NSMenuItem *)item {
    BOOL on = item.state != NSControlStateValueOn;
    int status = 0;
    [self run:@[@"--start-at-login", on ? @"on" : @"off"] status:&status];
    if (status == 0) item.state = on ? NSControlStateValueOn : NSControlStateValueOff;
}

- (void)aboutClicked:(id)sender {
    NSMutableAttributedString *credits = [[NSMutableAttributedString alloc] initWithString:
        @"Spoken turn alerts for live multiplayer Civilization VI, read from the game's own log files. No mod.\n\n"
        @"Free and open source (MIT license), by John Randall.\n"
        attributes:@{NSFontAttributeName: [NSFont systemFontOfSize:11], NSForegroundColorAttributeName: [NSColor labelColor]}];
    [credits appendAttributedString:[[NSAttributedString alloc] initWithString:kHomepage attributes:@{
        NSFontAttributeName: [NSFont systemFontOfSize:11], NSLinkAttributeName: [NSURL URLWithString:kHomepage]}]];
    [credits appendAttributedString:[[NSAttributedString alloc] initWithString:
        @"\n\nNot affiliated with or endorsed by Firaxis Games or 2K. Sid Meier's Civilization is their trademark."
        attributes:@{NSFontAttributeName: [NSFont systemFontOfSize:10], NSForegroundColorAttributeName: [NSColor secondaryLabelColor]}]];
    NSMutableParagraphStyle *centered = [[NSMutableParagraphStyle alloc] init];
    centered.alignment = NSTextAlignmentCenter;
    [credits addAttribute:NSParagraphStyleAttributeName value:centered range:NSMakeRange(0, credits.length)];
    [NSApp activateIgnoringOtherApps:YES];
    [NSApp orderFrontStandardAboutPanelWithOptions:@{
        NSAboutPanelOptionApplicationName: @"Civ VI Turn Announcer",
        NSAboutPanelOptionCredits: credits,
        @"Copyright": @"",
    }];
}

- (void)quitClicked:(id)sender {
    [self stop:0];
}

// --- the program that follows the game ------------------------------------------------------------

- (void)startEngine {
    NSString *script = [[NSBundle mainBundle] pathForResource:@"launch" ofType:@"sh"];
    if (!script) return;
    self.engine = [[NSTask alloc] init];
    self.engine.executableURL = [NSURL fileURLWithPath:@"/bin/sh"];
    self.engine.arguments = @[script];
    __weak Announcer *me = self;
    self.engine.terminationHandler = ^(NSTask *task) {
        // It stopped by itself (a second copy stepping aside, or a fault): an app with nothing behind it
        // would only pretend to be listening, so go with it.
        dispatch_async(dispatch_get_main_queue(), ^{ if (!me.quitting) exit(task.terminationStatus); });
    };
    [self.engine launchAndReturnError:nil];
}

- (void)stop:(int)status {
    self.quitting = YES;
    if (self.engine.running) {
        [self.engine terminate];
        NSDate *limit = [NSDate dateWithTimeIntervalSinceNow:3];
        while (self.engine.running && [limit timeIntervalSinceNow] > 0) usleep(50000);
    }
    exit(status);
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    self.command = [[NSBundle mainBundle] objectForInfoDictionaryKey:@"Civ6TurnAnnouncerCommand"] ?: @"";
    self.statusItem = [[NSStatusBar systemStatusBar] statusItemWithLength:NSVariableStatusItemLength];
    self.statusItem.autosaveName = @"Civ VI Turn Announcer";
    NSString *picture = [[NSBundle mainBundle] pathForResource:@"MenuBarIcon" ofType:@"png"];
    NSImage *image = picture ? [[NSImage alloc] initWithContentsOfFile:picture] : nil;
    if (image && image.size.height > 0) {
        image.size = NSMakeSize(image.size.width * 18 / image.size.height, 18);  // drawn at four times its size
    } else {
        image = [NSImage imageWithSystemSymbolName:@"megaphone" accessibilityDescription:@"Civ VI Turn Announcer"];
    }
    image.template = YES;
    self.statusItem.button.image = image;
    self.statusItem.button.toolTip = @"Civ VI Turn Announcer";
    [self.statusItem.button setAccessibilityLabel:@"Civ VI Turn Announcer"];
    [self buildMenu];
    [self startEngine];
}

- (void)applicationWillTerminate:(NSNotification *)notification {
    if (self.engine.running) [self.engine terminate];
}

@end

int main(void) {
    @autoreleasepool {
        NSApplication *application = [NSApplication sharedApplication];
        [application setActivationPolicy:NSApplicationActivationPolicyAccessory];
        Announcer *announcer = [[Announcer alloc] init];
        application.delegate = announcer;
        // Logging out, or anything else that asks the app to stop: stop the program behind it too.
        signal(SIGTERM, SIG_IGN);
        dispatch_source_t term = dispatch_source_create(DISPATCH_SOURCE_TYPE_SIGNAL, SIGTERM, 0, dispatch_get_main_queue());
        dispatch_source_set_event_handler(term, ^{ [announcer stop:0]; });
        dispatch_resume(term);
        [application run];
    }
    return 0;
}
