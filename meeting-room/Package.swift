// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "KaiMeetingRoom",
    platforms: [.macOS(.v14)],
    targets: [
        .target(name: "MeetingRoomCore", path: "Sources/MeetingRoom"),
        .executableTarget(name: "KaiMeetingRoom", dependencies: ["MeetingRoomCore"], path: "Sources/App"),
        .testTarget(name: "MeetingRoomTests", dependencies: ["MeetingRoomCore"], path: "Tests/MeetingRoomTests"),
    ]
)
