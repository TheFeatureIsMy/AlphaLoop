import XCTest

final class AlphaLoopIOSUITests: XCTestCase {
    func testLoginAndFourTabNavigation() {
        let app = XCUIApplication()
        app.launchArguments = [
            "-autoLoginEmail", "ios@example.com",
            "-autoLoginPassword", "secret123",
        ]
        app.launch()

        // Tab 1: Pulse (态势)
        XCTAssertTrue(app.staticTexts["态势"].waitForExistence(timeout: 15))

        // Tab 2: Signals (情报)
        app.tabBars.buttons["情报"].tap()
        XCTAssertTrue(app.staticTexts["情报"].waitForExistence(timeout: 15))

        // Tab 3: Trade (交易)
        app.tabBars.buttons["交易"].tap()
        XCTAssertTrue(app.staticTexts["交易"].waitForExistence(timeout: 15))
        XCTAssertTrue(app.buttons["快捷下单"].waitForExistence(timeout: 10))

        // Tab 4: Shield (风控)
        app.tabBars.buttons["风控"].tap()
        XCTAssertTrue(app.staticTexts["风控"].waitForExistence(timeout: 15))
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
        XCTAssertTrue(
            app.descendants(matching: .any)
                .matching(NSPredicate(format: "label CONTAINS 'iosuser' OR label CONTAINS 'ios@example.com'"))
                .firstMatch.waitForExistence(timeout: 10)
        )
    }
}
