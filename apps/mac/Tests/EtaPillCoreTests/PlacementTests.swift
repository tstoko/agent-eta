import CoreGraphics
import Foundation
import Testing

@testable import EtaPillCore

@Suite struct PlacementTests {
    let size = CGSize(width: 44, height: 22)
    let laptop = Display(id: "laptop", visible: CGRect(x: 0, y: 70, width: 1280, height: 730))
    let monitor = Display(id: "monitor", visible: CGRect(x: 1280, y: 0, width: 2560, height: 1400))

    @Test func startsAtTheBottomRight() {
        #expect(
            Placement().frame(size: size, displays: [laptop])
                == CGRect(x: 1280 - 12 - 44, y: 82, width: 44, height: 22))
    }

    @Test func corners() {
        var place = Placement()
        let expected: [Corner: CGPoint] = [
            .bottomRight: .init(x: 1224, y: 82), .bottomLeft: .init(x: 12, y: 82),
            .topRight: .init(x: 1224, y: 766), .topLeft: .init(x: 12, y: 766),
        ]
        for corner in Corner.allCases {
            place.move(to: corner, displays: [laptop])
            #expect(place.frame(size: size, displays: [laptop])?.origin == expected[corner])
        }
    }

    @Test func staysWhereItWasPut() throws {
        var place = Placement()
        let put = CGRect(x: 1900, y: 700, width: 44, height: 22)
        place.put(put, displays: [laptop, monitor])
        let again = try JSONDecoder().decode(Placement.self, from: JSONEncoder().encode(place))
        let frame = try #require(again.frame(size: size, displays: [laptop, monitor]))
        #expect(abs(frame.minX - put.minX) < 0.5 && abs(frame.minY - put.minY) < 0.5)
    }

    @Test func droppedOverAnEdgeItComesBack() {
        var place = Placement()
        place.put(CGRect(x: 1270, y: 20, width: 44, height: 22), displays: [laptop])
        #expect(
            place.frame(size: size, displays: [laptop])?.origin == CGPoint(x: 1224, y: 82))
    }

    @Test func anUnpluggedDisplayMovesItToTheOneThatIsLeft() {
        var place = Placement()
        place.move(to: .topLeft, displays: [laptop])
        place.put(CGRect(x: 3700, y: 12, width: 44, height: 22), displays: [laptop, monitor])
        // Where it was on the laptop before, not lost and not off the screen.
        #expect(place.frame(size: size, displays: [laptop])?.origin == CGPoint(x: 12, y: 766))
        #expect(monitor.visible.contains(place.frame(size: size, displays: [laptop, monitor])!))
    }

    @Test func aDisplayNeverUsedGetsTheSameSpot() {
        var place = Placement()
        place.put(CGRect(x: 1292, y: 12, width: 44, height: 22), displays: [laptop, monitor])
        #expect(place.frame(size: size, displays: [laptop])?.origin == CGPoint(x: 12, y: 82))
    }

    @Test func aSmallerResolutionKeepsItVisible() {
        var place = Placement()
        place.put(CGRect(x: 3700, y: 1300, width: 44, height: 22), displays: [monitor])
        let small = Display(id: "monitor", visible: CGRect(x: 1280, y: 0, width: 800, height: 500))
        #expect(small.visible.contains(place.frame(size: size, displays: [small])!))
    }

    @Test func damagedValuesAreHarmless() throws {
        let data = Data(#"{"display":"laptop","spots":{"laptop":{"x":1e9,"y":-4}}}"#.utf8)
        let place = try JSONDecoder().decode(Placement.self, from: data)
        #expect(laptop.visible.contains(place.frame(size: size, displays: [laptop])!))
    }

    @Test func withoutADisplayThereIsNoFrame() {
        #expect(Placement().frame(size: size, displays: []) == nil)
    }

    @Test(arguments: Corner.allCases) func growsAwayFromTheEdge(corner: Corner) {
        var place = Placement()
        place.move(to: corner, displays: [laptop])
        let pill = place.frame(size: size, displays: [laptop])!
        #expect(anchor(of: pill, in: laptop.visible) == corner)
        let open = grown(pill, to: CGSize(width: 300, height: 280), from: corner, in: laptop.visible)
        #expect(laptop.visible.contains(open) && open.contains(pill))
        #expect(open.size == CGSize(width: 300, height: 280))
        #expect(corner.isRight ? open.maxX == pill.maxX : open.minX == pill.minX)
        #expect(corner.isTop ? open.maxY == pill.maxY : open.minY == pill.minY)
    }

    @Test func growsIntoTheScreenFromAnywhere() {
        for x in stride(from: 12.0, through: 1224, by: 101) {
            for y in stride(from: 82.0, through: 766, by: 57) {
                let pill = CGRect(origin: .init(x: x, y: y), size: size)
                let open = grown(
                    pill, to: CGSize(width: 300, height: 280),
                    from: anchor(of: pill, in: laptop.visible), in: laptop.visible)
                #expect(laptop.visible.contains(open) && open.contains(pill))
            }
        }
    }

    @Test func onAShortScreenThePanelMovesUntilItIsVisible() {
        let short = CGRect(x: 0, y: 0, width: 1024, height: 600)
        let pill = CGRect(x: 968, y: 280, width: 44, height: 22)
        let open = grown(
            pill, to: CGSize(width: 300, height: 337), from: anchor(of: pill, in: short), in: short)
        #expect(short.contains(open) && open.contains(pill))
    }
}
