import XCTest

final class AlphaLoopIOSUITests: XCTestCase {
    @MainActor
    func testLoginAndFourTabQuantNavigation() {
        let app = XCUIApplication()
        app.launchArguments = [
            "-autoLoginEmail", "ios@example.com",
            "-autoLoginPassword", "secret123",
        ]
        app.launch()

        // Tab 1: Pulse Cockpit (态势)
        XCTAssertTrue(app.navigationBars["态势"].waitForExistence(timeout: 15))

        // Tab 2: Strategy Execution (策略实况)
        app.tabBars.buttons["策略实况"].tap()
        XCTAssertTrue(app.navigationBars["策略实况"].waitForExistence(timeout: 15))

        // Tab 3: Opportunities & AI News Timeline (机会)
        app.tabBars.buttons["机会"].tap()
        XCTAssertTrue(app.navigationBars["机会"].waitForExistence(timeout: 15))

        // Tab 4: Risk Shield (风控)
        app.tabBars.buttons["风控"].tap()
        XCTAssertTrue(app.navigationBars["风控"].waitForExistence(timeout: 15))
        XCTAssertTrue(
            app.buttons["禁止新开仓"].waitForExistence(timeout: 15)
                || app.buttons["Face ID 解除禁止新开仓"].exists
        )

        // Return to Pulse and open Profile & Settings Sheet
        app.tabBars.buttons["态势"].tap()
        let settingsBtn = app.buttons["设置"]
        XCTAssertTrue(settingsBtn.waitForExistence(timeout: 10))
        settingsBtn.tap()

        XCTAssertTrue(app.staticTexts["账户与租户"].waitForExistence(timeout: 10))
        let nativeSection = app.staticTexts["iOS 原生能力"]
        for _ in 0..<4 {
            if nativeSection.exists { break }
            app.swipeUp()
        }
        XCTAssertTrue(nativeSection.waitForExistence(timeout: 10))
    }

    /// Captures full-resolution real iOS 26 Simulator screenshots for visual inspection before release.
    @MainActor
    func testCaptureSimulatorPreviews() {
        let app = XCUIApplication()
        app.launchArguments = [
            "-autoLoginEmail", "ios@example.com",
            "-autoLoginPassword", "secret123",
        ]
        app.launch()

        func capture(_ name: String) {
            Thread.sleep(forTimeInterval: 1.2)
            let shot = XCUIScreen.main.screenshot()
            let att = XCTAttachment(screenshot: shot)
            att.name = name
            att.lifetime = .keepAlways
            add(att)
        }

        // 1. Pulse Cockpit
        XCTAssertTrue(app.navigationBars["态势"].waitForExistence(timeout: 15))
        capture("01_pulse")

        // 2. Strategy Execution
        app.tabBars.buttons["策略实况"].tap()
        XCTAssertTrue(app.navigationBars["策略实况"].waitForExistence(timeout: 15))
        capture("02_strategies")

        // 3. Opportunities Feed
        app.tabBars.buttons["机会"].tap()
        XCTAssertTrue(app.navigationBars["机会"].waitForExistence(timeout: 15))
        capture("03_opportunities")

        // 4. AI News Timeline
        let newsSeg = app.buttons["快讯时间线"]
        if newsSeg.waitForExistence(timeout: 5) {
            newsSeg.tap()
            capture("04_news_timeline")
            app.buttons["跟单机会"].tap()
            Thread.sleep(forTimeInterval: 0.6)
        }

        // 5. Smart Follow Sheet (Leverage / Margin / SL-TP)
        let followBtn = app.buttons.matching(NSPredicate(format: "label CONTAINS '跟单'")).firstMatch
        if followBtn.waitForExistence(timeout: 5) {
            followBtn.tap()
            capture("05_follow_sheet")
            let closeBtn = app.buttons["关闭"]
            if closeBtn.waitForExistence(timeout: 3) {
                closeBtn.tap()
            }
        }

        // 6. Risk Shield
        app.tabBars.buttons["风控"].tap()
        XCTAssertTrue(app.navigationBars["风控"].waitForExistence(timeout: 15))
        capture("06_shield")
    }
}
