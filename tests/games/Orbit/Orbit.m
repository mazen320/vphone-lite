#ifdef ORBIT_LOCAL_LLVM
#include "OrbitPublicAPI.h"
#else
#import <UIKit/UIKit.h>
#import <QuartzCore/QuartzCore.h>
#include <math.h>
#endif
#include "OrbitLogic.h"

static UIColor *rgb(unsigned hex) {
    return [UIColor colorWithRed:(hex >> 16) / 255.0 green:((hex >> 8) & 255) / 255.0
                           blue:(hex & 255) / 255.0 alpha:1.0];
}

enum { Night = 0x091228, Ice = 0xEFFAFF, Cool = 0xA7B9DA, Mint = 0x75F8D4,
       Gold = 0xFFCC57, Rose = 0xFF6381, Ink = 0x172746, Ticks = 60 };

static UILabel *label(UIView *view, unsigned color, double size, double weight) {
    UILabel *item = [UILabel new];
    item.textAlignment = NSTextAlignmentCenter;
    item.font = [UIFont monospacedDigitSystemFontOfSize:size weight:weight];
    item.textColor = rgb(color);
    item.adjustsFontSizeToFitWidth = YES;
    item.minimumScaleFactor = 0.65;
    [view addSubview:item];
    return item;
}

static CALayer *shape(CALayer *surface, unsigned color) {
    CALayer *layer = [CALayer layer];
    layer.backgroundColor = rgb(color).CGColor;
    [surface addSublayer:layer];
    return layer;
}

static void place(CALayer *layer, double x, double y, double w, double h) {
    layer.bounds = (CGRect){{0, 0}, {w, h}};
    layer.position = (CGPoint){x, y};
    layer.cornerRadius = h * 0.5;
}

static CGRect row(double x, double y, double w, double h) {
    return (CGRect){{x, y - h / 2}, {w, h}};
}

@interface OrbitBoard : UIViewController
- (void)setPlayingInForeground:(BOOL)active;
@end

@implementation OrbitBoard {
    OrbitRound _round;
    OrbitStats _stats;
    CADisplayLink *_link;
    BOOL _running, _active, _fast;
    int _best, _lastSecond;
    double _start, _previous, _x, _y, _radius;
    UILabel *_title, *_target, *_record, *_count, *_points, *_remaining, *_tap, *_guide, *_statsLine;
    CALayer *_tracks[2], *_ticks[Ticks], *_pearl, *_halo, *_pointer;
    CALayer *_coins[RingSlots], *_mines[RingSlots];
}

- (BOOL)prefersStatusBarHidden { return YES; }

- (void)viewDidLoad {
    [super viewDidLoad];
    UIView *view = self.view;
    view.backgroundColor = rgb(Night);
    CALayer *base = view.layer;
    for (int n = 0; n < 2; ++n) {
        _tracks[n] = shape(base, n ? Night : 0x0F1D37);
        _tracks[n].borderWidth = 2;
        _tracks[n].borderColor = rgb(0x38537B).CGColor;
    }
    for (int i = 0; i < Ticks; ++i)
        _ticks[i] = shape(base, i % 5 ? 0x314A6D : 0x7A94BA);
    for (int i = 0; i < RingSlots; ++i) {
        _coins[i] = shape(base, Gold);
        _coins[i].borderWidth = 2;
        _coins[i].borderColor = rgb(0xFFF5C2).CGColor;
        _mines[i] = shape(base, Rose);
        place(shape(_mines[i], Night), 9, 9, 10, 3);
    }
    _pointer = shape(base, Mint);
    _halo = shape(base, Mint);
    _halo.opacity = 0.25f;
    _pearl = shape(base, Ice);
    _pearl.borderWidth = 3;
    _pearl.borderColor = rgb(Mint).CGColor;
    _title = label(view, Mint, 20, 0.6);
    _title.text = @"O R B I T";
    _title.textAlignment = NSTextAlignmentLeft;
    _target = label(view, Mint, 14, 0.55);
    _target.backgroundColor = rgb(Ink);
    _target.layer.cornerRadius = 16;
    _target.layer.masksToBounds = YES;
    _record = label(view, Cool, 14, 0.4);
    _record.textAlignment = NSTextAlignmentRight;
    _count = label(view, Cool, 11, 0.4);
    _points = label(view, Ice, 54, 0.65);
    _remaining = label(view, Mint, 15, 0.4);
    _tap = label(view, Night, 18, 0.5);
    _tap.backgroundColor = rgb(Mint);
    _tap.layer.cornerRadius = 24;
    _tap.layer.masksToBounds = YES;
    _guide = label(view, Cool, 15, 0.25);
    _guide.text = @"Catch gold at the top. Avoid pink.";
    _statsLine = label(view, Cool, 13, 0.25);
}

- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    UIEdgeInsets inset = self.view.safeAreaInsets;
    double w = self.view.bounds.size.width;
    double h = self.view.bounds.size.height - inset.top - inset.bottom;
    double top = inset.top;
    _x = w / 2;
    _y = top + 0.43 * h;
    _radius = 0.40 * w < 0.25 * h ? 0.40 * w : 0.25 * h;
    _title.frame = row(20, top + 0.06 * h, _x - 78, 34);
    _target.frame = row(_x - 49, top + 0.06 * h, 98, 34);
    _record.frame = row(_x + 58, top + 0.06 * h, _x - 78, 34);
    double inner = 0.72 * _radius;
    _count.frame = row(_x - inner, _y - 0.31 * _radius, 2 * inner, 18);
    _points.frame = row(_x - inner, _y, 2 * inner, 0.54 * _radius);
    _remaining.frame = row(_x - inner, _y + 0.32 * _radius, 2 * inner, 22);
    _tap.frame = row(32, top + 0.79 * h, w - 64, 48);
    _guide.frame = row(16, top + 0.87 * h, w - 32, 22);
    _statsLine.frame = row(12, top + 0.955 * h, w - 24, 22);
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    place(_tracks[0], _x, _y, 2 * _radius, 2 * _radius);
    place(_tracks[1], _x, _y, 2 * inner, 2 * inner);
    place(_pointer, _x, _y - _radius - 24, 22, 4);
    for (int i = 0; i < Ticks; ++i) {
        double angle = 6.28318530718 * i / Ticks;
        double size = i % 5 ? 2 : 4;
        place(_ticks[i], _x + (_radius + 15) * sin(angle),
              _y - (_radius + 15) * cos(angle), size, size);
    }
    [CATransaction commit];
    [self drawRound:YES];
}

- (void)drawRound:(BOOL)updateText {
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    for (int i = 0; i < RingSlots; ++i) {
        int index = _round.passed + i;
        _coins[i].hidden = _mines[i].hidden = index >= GateCount;
        if (index >= GateCount) continue;
        double angle = (_round.elapsed - crossing(index)) * 6.28318530718 /
                       (RingSlots * crossing(0));
        double dx = _radius * sin(angle), dy = -_radius * cos(angle);
        double good = goldLane(index) ? 0.72 : 1, bad = goldLane(index) ? 1 : 0.72;
        place(_coins[i], _x + good * dx, _y + good * dy, 16, 16);
        place(_mines[i], _x + bad * dx, _y + bad * dy, 18, 18);
        _coins[i].opacity = _mines[i].opacity = i == 0 ? 1 : (i == 3 ? 0.28f : 0.58f);
    }
    double y = _y - _radius * (1 - 0.28 * playerAt(&_round, _round.elapsed));
    place(_halo, _x, y, 38, 38);
    place(_pearl, _x, y, 22, 22);
    [CATransaction commit];
    if (!updateText) return;
    BOOL done = _round.passed == GateCount;
    _record.text = [NSString stringWithFormat:@"BEST  %02d / 20", _best];
    _target.text = _fast ? @"Aim 120 Hz" : @"Aim 60 Hz";
    _count.text = done ? @"F I N A L" : @"S C O R E";
    _points.text = [NSString stringWithFormat:@"%02d", _round.score];
    _remaining.text = done ? @"of 20" :
        [NSString stringWithFormat:@"%02d s", 24 - (int)_round.elapsed];
    _tap.text = done ? @"Tap to play again" : (_running ? @"Tap to switch rings" : @"Tap to start");
    if (!_stats.samples) {
        _statsLine.text = @"20 gates   /   24 seconds   /   2 rings";
    } else {
        unsigned p95 = p95ms(&_stats);
        _statsLine.text = [NSString stringWithFormat:@"Link %.1f Hz    p95 %u%@ ms    >50 ms  %u",
                        _stats.samples / _stats.seconds, p95, p95 == LastBin ? @"+" : @"", _stats.slow];
    }
}

- (void)pauseClock {
    [_link invalidate];
    _link = nil;
    _previous = 0;
}

- (void)startClock {
    if (!_running || !_active || _link) return;
    _start = CACurrentMediaTime() - _round.elapsed;
    _link = [CADisplayLink displayLinkWithTarget:self selector:@selector(tick:)];
    float preferred = _fast ? 120 : 60;
    _link.preferredFrameRateRange = (CAFrameRateRange){60, preferred, preferred};
    [_link addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
}

- (void)setPlayingInForeground:(BOOL)active {
    _active = active;
    if (active) [self startClock];
    else [self pauseClock];
}

- (void)tick:(CADisplayLink *)link {
    double now = CACurrentMediaTime();
    if (_previous) recordGap(&_stats, now - _previous);
    _previous = now;
    int before = _round.passed;
    advanceRound(&_round, now - _start);
    if (_round.passed == GateCount) {
        [self pauseClock];
        _running = NO;
        if (_round.score > _best) _best = _round.score;
    }
    int second = (int)_round.elapsed;
    [self drawRound:!_running || before != _round.passed || _lastSecond != second];
    _lastSecond = second;
}

- (void)touchesBegan:(NSSet *)touches withEvent:(UIEvent *)event {
    if (!_active) return;
    if (!_running) {
        CGPoint where = [(UITouch *)touches.anyObject locationInView:_target];
        if (where.x >= 0 && where.x < _target.bounds.size.width &&
            where.y >= -5 && where.y < _target.bounds.size.height + 5) {
            _fast = !_fast;
            // Do not label the previous round with the new target.
            _round = (OrbitRound){0};
            _stats = (OrbitStats){0};
            [self drawRound:YES];
            return;
        }
    }
    if (_running) {
        switchLane(&_round, CACurrentMediaTime() - _start);
    } else {
        _round = (OrbitRound){0};
        _stats = (OrbitStats){0};
        _lastSecond = 0;
        _running = YES;
        [self startClock];
    }
    [self drawRound:YES];
}
@end

@interface OrbitScene : UIResponder <UIWindowSceneDelegate>
@property(nonatomic, strong) UIWindow *window;
@end

@implementation OrbitScene {
    OrbitBoard *_board;
}
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session
      options:(UISceneConnectionOptions *)options {
    _board = [OrbitBoard new];
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = _board;
    [self.window makeKeyAndVisible];
}
- (void)sceneDidBecomeActive:(UIScene *)scene { [_board setPlayingInForeground:YES]; }
- (void)sceneWillResignActive:(UIScene *)scene { [_board setPlayingInForeground:NO]; }
- (void)sceneDidDisconnect:(UIScene *)scene { [_board setPlayingInForeground:NO]; }
@end

@interface OrbitApp : UIResponder <UIApplicationDelegate>
@end
@implementation OrbitApp
@end

int main(int argc, char *argv[]) {
    @autoreleasepool { return UIApplicationMain(argc, argv, nil, @"OrbitApp"); }
}
