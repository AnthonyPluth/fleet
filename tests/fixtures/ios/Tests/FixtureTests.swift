import XCTest
@testable import Fixture

final class FixtureTests: XCTestCase {
    func testTheAppFindsItsPage() throws {
        let page = try String(contentsOf: XCTUnwrap(Page.url), encoding: .utf8)
        XCTAssertTrue(page.contains("The self-test's page."))
    }
}
