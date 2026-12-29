import XCTest

final class AlphaLoopIOSUITests: XCTestCase {
    func testLoginAndFourTabQuantNavigation() {
        let app = XCUIApplication()
        app.launchArguments = [
            "-autoLoginEmail", "ios@example.com",
            "-autoLoginPassword", "secret123",
        ]
        app.launch()

        // Tab 1: Pulse Cockpit (态势)
        XCTAssertTrue(app.staticTexts["态势"].waitForExistence(timeout: 15))

        // Tab 2: Strategy Live Arena (策略实况)
        app.tabBars.buttons["策略实况"].tap()
        XCTAssertTrue(app.staticTexts["策略实况"].waitForExistence(timeout: 15))

        // Tab 3: Opportunities & AI News Timeline (机会)
        app.tabBars.buttons["机会"].tap()
        XCTAssertTrue(app.staticTexts["机会"].waitForExistence(timeout: 15))

        // Tab 4: Risk Shield (风控)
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
        XCTAssertTrue(app.staticTexts["iOS 原生能力"].waitForExistence(timeout: 10))
    }
}
