import XCTest

final class AlphaLoopIOSUITests: XCTestCase {
    override func setUp() {
        super.setUp()
        continueAfterFailure = false
    }

    @MainActor
    private func launchMockApp() -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = [
            "-uiTestMockMode", "YES",
            "-apiBaseURL", "http://127.0.0.1:8000",
            "-app.language", "zh-CN",
            "-ios.accountMode", "paper",
        ]
        app.launch()
        return app
    }

    @MainActor
    private func elementById(_ app: XCUIApplication, _ id: String) -> XCUIElement {
        app.descendants(matching: .any).matching(identifier: id).firstMatch
    }

    @MainActor
    @discardableResult
    private func scrollUntilHittable(_ app: XCUIApplication, _ element: XCUIElement, maxSwipes: Int = 10) -> Bool {
        for _ in 0..<maxSwipes {
            if element.exists && element.isHittable { return true }
            app.swipeUp()
            _ = element.waitForExistence(timeout: 0.8)
        }
        return element.exists && element.isHittable
    }

    @MainActor
    private func scrollBackToTop(_ app: XCUIApplication, _ element: XCUIElement, maxSwipes: Int = 10) -> Bool {
        for _ in 0..<maxSwipes {
            if element.exists && element.isHittable { return true }
            app.swipeDown()
        }
        return element.exists && element.isHittable
    }

    @MainActor
    private func waitForPredicate(_ predicate: NSPredicate, on element: XCUIElement, timeout: TimeInterval) -> Bool {
        let exp = expectation(for: predicate, evaluatedWith: element)
        return XCTWaiter.wait(for: [exp], timeout: timeout) == .completed
    }

    @MainActor
    func testLoginAndFourTabQuantNavigation() {
        let app = launchMockApp()

        // Tab 1: Cockpit Pulse (态势)
        XCTAssertTrue(app.navigationBars["态势"].waitForExistence(timeout: 15))

        // Tab 2: Unified Strategies & Positions (策略实况)
        app.tabBars.buttons["策略实况"].tap()
        XCTAssertTrue(app.navigationBars["策略实况"].waitForExistence(timeout: 15))

        // Tab 3: Risk Shield (风控)
        app.tabBars.buttons["风控"].tap()
        XCTAssertTrue(app.navigationBars["风控"].waitForExistence(timeout: 15))
        XCTAssertTrue(
            app.buttons["manual-block-toggle-button"].waitForExistence(timeout: 15)
                || app.buttons["禁止新开仓"].exists
                || app.buttons["Face ID 解除禁止新开仓"].exists
        )

        // Return to Pulse and open Profile & Settings Sheet
        app.tabBars.buttons["态势"].tap()
        let settingsBtn = app.buttons["设置"]
        XCTAssertTrue(settingsBtn.waitForExistence(timeout: 10))
        settingsBtn.tap()

        XCTAssertTrue(app.staticTexts["账户与租户"].waitForExistence(timeout: 10))
        let nativeSection = app.staticTexts["iOS 原生能力"]
        for _ in 0..<5 {
            if nativeSection.exists { break }
            app.swipeUp()
        }
        XCTAssertTrue(nativeSection.waitForExistence(timeout: 10))

        let doneBtn = app.navigationBars.buttons["完成"]
        XCTAssertTrue(doneBtn.waitForExistence(timeout: 5))
        doneBtn.tap()
        XCTAssertTrue(app.navigationBars["态势"].waitForExistence(timeout: 10))
    }

    @MainActor
    func testPositionDetailCloseJourney() {
        let app = launchMockApp()
        XCTAssertTrue(app.navigationBars["态势"].waitForExistence(timeout: 15))

        let rowLink = elementById(app, "position-link-paper-pos-btc-001")
        XCTAssertTrue(scrollUntilHittable(app, rowLink), "BTC paper position row should be reachable on Pulse")
        rowLink.tap()

        XCTAssertTrue(app.navigationBars["持仓详情"].waitForExistence(timeout: 10))
        let closeBtn = elementById(app, "position-detail-close-button")
        XCTAssertTrue(scrollUntilHittable(app, closeBtn), "Close button should be reachable in position detail")
        closeBtn.tap()

        let confirmBtn = app.buttons["确认平仓"].firstMatch
        XCTAssertTrue(confirmBtn.waitForExistence(timeout: 5))
        confirmBtn.tap()

        // Paper close pops back to Pulse, shows toast, and refreshes open positions.
        XCTAssertTrue(app.navigationBars["态势"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts["已平仓"].waitForExistence(timeout: 5))
        XCTAssertTrue(
            waitForPredicate(NSPredicate(format: "exists == false"), on: rowLink, timeout: 15),
            "Closed paper position must disappear from Pulse open positions"
        )
    }

    @MainActor
    func testAlertManagementJourney() {
        let app = launchMockApp()
        XCTAssertTrue(app.navigationBars["态势"].waitForExistence(timeout: 15))

        let alertsRow = elementById(app, "open-alerts-row")
        XCTAssertTrue(scrollUntilHittable(app, alertsRow), "Price alerts hub row should be reachable on Pulse")
        alertsRow.tap()
        XCTAssertTrue(app.navigationBars["机会"].waitForExistence(timeout: 10))

        let newAlertBtn = elementById(app, "new-alert-button")
        XCTAssertTrue(newAlertBtn.waitForExistence(timeout: 10))

        // 1. Toggle seeded enabled rule 101 -> 已停用
        let toggle101 = elementById(app, "toggle-alert-101")
        XCTAssertTrue(scrollUntilHittable(app, toggle101))
        XCTAssertTrue(toggle101.label.contains("已启用"))
        toggle101.tap()
        XCTAssertTrue(
            waitForPredicate(NSPredicate(format: "label CONTAINS '已停用'"), on: toggle101, timeout: 8),
            "Toggle must switch rule 101 to disabled"
        )

        // 2. Delete seeded rule 102
        let delete102 = elementById(app, "delete-alert-102")
        XCTAssertTrue(scrollUntilHittable(app, delete102))
        delete102.tap()
        XCTAssertTrue(
            waitForPredicate(NSPredicate(format: "exists == false"), on: delete102, timeout: 10),
            "Deleted rule 102 must be removed from list"
        )

        // 3. Create a new alert via sheet (stub assigns id 103 and inserts at index 0)
        XCTAssertTrue(scrollBackToTop(app, newAlertBtn))
        newAlertBtn.tap()

        let saveBtn = elementById(app, "alert-save-button")
        XCTAssertTrue(saveBtn.waitForExistence(timeout: 10))
        saveBtn.tap()

        let toggle103 = elementById(app, "toggle-alert-103")
        XCTAssertTrue(scrollBackToTop(app, toggle103, maxSwipes: 4))
        XCTAssertTrue(toggle103.waitForExistence(timeout: 10))
    }

    /// Captures full-resolution real iOS 26 Simulator screenshots for visual inspection before release.
    @MainActor
    func testCaptureSimulatorPreviews() {
        let app = launchMockApp()

        func capture(_ name: String) {
            Thread.sleep(forTimeInterval: 1.0)
            let shot = XCUIScreen.main.screenshot()
            let att = XCTAttachment(screenshot: shot)
            att.name = name
            att.lifetime = .keepAlways
            add(att)
        }

        // 1. Cockpit Pulse
        XCTAssertTrue(app.navigationBars["态势"].waitForExistence(timeout: 15))
        capture("01_pulse")

        // 2. Unified Strategies & Execution
        app.tabBars.buttons["策略实况"].tap()
        XCTAssertTrue(app.navigationBars["策略实况"].waitForExistence(timeout: 15))
        capture("02_strategies")

        // 3. Strategy Detail with 120Hz Native Canvas Topology + Unified Positions
        let firstStrategy = elementById(app, "strategy-link-11")
        if firstStrategy.waitForExistence(timeout: 5) && firstStrategy.isHittable {
            firstStrategy.tap()
            Thread.sleep(forTimeInterval: 0.8)
            capture("03_strategy_detail")
            let backBtn = app.navigationBars.buttons.element(boundBy: 0)
            if backBtn.exists { backBtn.tap() }
        }

        // 4. AI Signals & Opportunities (pushed cleanly from Pulse)
        app.tabBars.buttons["态势"].tap()
        let oppRow = elementById(app, "open-opportunities-row")
        if scrollUntilHittable(app, oppRow) {
            oppRow.tap()
            if app.navigationBars["机会"].waitForExistence(timeout: 10) {
                capture("04_opportunities")

                // 5. Robinhood / Revolut Style Trade Ticket Sheet
                let followBtn = app.buttons.matching(NSPredicate(format: "label CONTAINS '跟单'")).firstMatch
                if followBtn.waitForExistence(timeout: 5) {
                    if !followBtn.isHittable { app.swipeUp() }
                    followBtn.tap()
                    capture("05_follow_sheet")
                    let closeBtn = app.buttons["follow-sheet-close"].exists ? app.buttons["follow-sheet-close"] : app.buttons["关闭"]
                    if closeBtn.waitForExistence(timeout: 3) { closeBtn.tap() }
                }
                // Pop pushed "机会" back to "态势" root so step 7 can reach positions cleanly.
                let oppBack = app.navigationBars["机会"].buttons.element(boundBy: 0)
                if oppBack.waitForExistence(timeout: 3) { oppBack.tap() }
            }
        }

        // 6. Risk Shield (Swiss Guard Water-Levels + CoreHaptics Emergency Lever)
        app.tabBars.buttons["风控"].tap()
        XCTAssertTrue(app.navigationBars["风控"].waitForExistence(timeout: 15))
        capture("06_shield")

        // 7. Native CandleKit Symbol Terminal (Real Crypto SVG + Candlesticks + Indicators + Order Lines)
        app.tabBars.buttons["态势"].tap()
        if !app.navigationBars["态势"].waitForExistence(timeout: 4),
           app.navigationBars["机会"].exists {
            let oppBack = app.navigationBars["机会"].buttons.element(boundBy: 0)
            if oppBack.exists { oppBack.tap() }
        }
        XCTAssertTrue(app.navigationBars["态势"].waitForExistence(timeout: 15))
        let posRow = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH 'position-link-'")).firstMatch
        XCTAssertTrue(scrollUntilHittable(app, posRow))
        posRow.tap()
        let chartBtn = elementById(app, "open-symbol-chart")
        XCTAssertTrue(chartBtn.waitForExistence(timeout: 8))
        chartBtn.tap()
        XCTAssertTrue(elementById(app, "tf-1h").waitForExistence(timeout: 12))
        _ = elementById(app, "candlekit-chart").waitForExistence(timeout: 8)
        Thread.sleep(forTimeInterval: 1.5)
        capture("07_symbol_detail")
    }
}
