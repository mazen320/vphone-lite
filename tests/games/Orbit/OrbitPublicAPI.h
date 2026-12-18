// Handwritten declarations for just the public calls in Orbit.m. The Xcode build
// imports Apple's headers instead. No implementation, SDK, or framework included.
#pragma once
#ifndef ORBIT_LOCAL_LLVM
#error This file is only for the optional LLVM check.
#endif
typedef _Bool BOOL;
typedef struct CGPoint { double x, y; } CGPoint;
typedef struct CGSize { double width, height; } CGSize;
typedef struct CGRect { CGPoint origin; CGSize size; } CGRect;
typedef struct UIEdgeInsets { double top, left, bottom, right; } UIEdgeInsets;
typedef struct CGColor *CGColorRef;
#define YES ((BOOL)1)
#define NO ((BOOL)0)
#define nil ((id)0)
enum { NSTextAlignmentLeft, NSTextAlignmentCenter, NSTextAlignmentRight };
double sin(double);
double cos(double);
double CACurrentMediaTime(void);
@class NSString, NSSet, UIScene, UISceneSession, UISceneConnectionOptions, UIWindowScene, UIEvent;
extern NSString *const NSRunLoopCommonModes;
int UIApplicationMain(int, char **, NSString *, NSString *);

__attribute__((objc_root_class))
@interface NSObject
+ (instancetype)new;
+ (instancetype)alloc;
@end
@interface NSString : NSObject
+ (instancetype)stringWithFormat:(NSString *)format, ... __attribute__((format(__NSString__, 1, 2)));
@end
@interface NSRunLoop : NSObject
+ (instancetype)mainRunLoop;
@end
@interface UIColor : NSObject
+ (instancetype)colorWithRed:(double)r green:(double)g blue:(double)b alpha:(double)a;
@property(readonly) CGColorRef CGColor;
@end
@interface UIFont : NSObject
+ (instancetype)monospacedDigitSystemFontOfSize:(double)size weight:(double)weight;
@end
@interface CALayer : NSObject
+ (instancetype)layer;
- (void)addSublayer:(CALayer *)layer;
@property CGColorRef backgroundColor, borderColor;
@property CGRect bounds;
@property CGPoint position;
@property double cornerRadius, borderWidth;
@property float opacity;
@property BOOL masksToBounds;
@property(getter=isHidden) BOOL hidden;
@end
@interface CATransaction : NSObject
+ (void)begin;
+ (void)setDisableActions:(BOOL)disable;
+ (void)commit;
@end
typedef struct CAFrameRateRange { float minimum, maximum, preferred; } CAFrameRateRange;
@class UIView, UITouch;
@interface NSSet : NSObject
@property(readonly) UITouch *anyObject;
@end
@interface UITouch : NSObject
- (CGPoint)locationInView:(UIView *)view;
@end
@interface CADisplayLink : NSObject
+ (instancetype)displayLinkWithTarget:(id)target selector:(SEL)selector;
- (void)addToRunLoop:(NSRunLoop *)loop forMode:(NSString *)mode;
- (void)invalidate;
@property CAFrameRateRange preferredFrameRateRange;
@end
@interface UIResponder : NSObject
- (void)touchesBegan:(NSSet *)touches withEvent:(UIEvent *)event;
@end
@interface UIView : UIResponder
@property(readonly) CALayer *layer;
@property(strong) UIColor *backgroundColor;
@property CGRect bounds, frame;
@property(readonly) UIEdgeInsets safeAreaInsets;
- (void)addSubview:(UIView *)view;
@end
@interface UILabel : UIView
@property long textAlignment;
@property(strong) UIFont *font;
@property(strong) UIColor *textColor;
@property(copy) NSString *text;
@property BOOL adjustsFontSizeToFitWidth;
@property double minimumScaleFactor;
@end
@interface UIViewController : UIResponder
@property(strong) UIView *view;
- (void)viewDidLoad;
- (void)viewDidLayoutSubviews;
@end
@interface UIWindow : UIView
- (instancetype)initWithWindowScene:(UIWindowScene *)scene;
@property(strong) UIViewController *rootViewController;
- (void)makeKeyAndVisible;
@end
@protocol UIWindowSceneDelegate
@end
@protocol UIApplicationDelegate
@end
