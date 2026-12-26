import SwiftUI

enum Page {
    static var url: URL? {
        Bundle.main.url(forResource: "index", withExtension: "html", subdirectory: "public")
    }
}

struct PageView: View {
    var body: some View {
        Text(Page.url == nil ? "No page" : "Page")
    }
}

@main
struct FixtureApp: App {
    var body: some Scene {
        WindowGroup {
            PageView()
        }
    }
}
