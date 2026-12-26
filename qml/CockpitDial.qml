import QtQuick
import QtQuick.Shapes

// One dial of the "Turbo Dash Cockpit" layout (the mockup's 600 px SVG
// dial, used twice: RPM/gear left, boost right). A 270° arc that starts at
// the bottom-left (135° clockwise from 3 o'clock, the SVG's rotate(135)) and
// sweeps clockwise over the top: the full track, the red zone from `zoneFrom`
// to the end, and the value fill from 0 on top of both. Numerals sit inside
// the arc; a label / big value / sub / unit stack is centred in the middle.
// Pure presentation: the layout decides every text and colour.
Item {
    id: dial
    width: 600
    height: 600

    property real frac: 0              // value fill, fraction of the arc
    property color fillColor: Theme.turboLabel
    property real zoneFrom: 1          // red zone start, fraction of the arc
    property int divisions: 7          // numerals at 0..divisions
    property var tickText: i => String(i)

    property string label: ""
    property string big: ""
    property real bigSize: 260
    property color bigColor: Theme.turboPaper
    property string sub: ""
    property color subColor: Theme.turboPaper
    property string unit: ""

    // SVG geometry: arc centreline radius 270, 14 px butt-capped stroke
    readonly property real arcR: 270
    readonly property real arcStart: 135
    readonly property real arcSweep: 270

    component Arc: Shape {
        id: arc
        property real from: 0
        property real to: 1
        property color stroke
        anchors.fill: parent
        visible: to > from
        ShapePath {
            strokeWidth: 14
            strokeColor: arc.stroke
            fillColor: "transparent"
            capStyle: ShapePath.FlatCap
            PathAngleArc {
                centerX: dial.width / 2
                centerY: dial.height / 2
                radiusX: dial.arcR
                radiusY: dial.arcR
                startAngle: dial.arcStart + dial.arcSweep * arc.from
                sweepAngle: dial.arcSweep * (arc.to - arc.from)
            }
        }
    }
    Arc { stroke: Theme.cockpitTrack }
    Arc { from: dial.zoneFrom; stroke: Theme.cockpitZone }
    Arc { to: Math.max(0, Math.min(1, dial.frac)); stroke: dial.fillColor }

    // numerals on the r=224 circle (46 px inside the arc). The SVG anchors
    // them with dominant-baseline "middle" = half the x-height above the
    // alphabetic baseline (Barlow Condensed: 0.506 em), hence the +7 px.
    // Red from the zone start on (informational, so dimmed at night like
    // the zone itself; the epsilon absorbs float rounding, 6/7 vs 6000/7000).
    Repeater {
        model: dial.divisions + 1
        delegate: Text {
            readonly property real f: index / dial.divisions
            readonly property real a: (dial.arcStart + dial.arcSweep * f) * Math.PI / 180
            x: dial.width / 2 + 224 * Math.cos(a) - width / 2
            y: dial.height / 2 + 224 * Math.sin(a) + 0.253 * font.pixelSize - baselineOffset
            text: dial.tickText(index)
            font.family: Theme.fontCondensed
            font.weight: Font.Normal
            font.pixelSize: 28
            color: f >= dial.zoneFrom - 1e-9 ? Theme.d(Theme.turboCrit) : Theme.cockpitTick
        }
    }

    // centre stack, laid out like the mockup's flex column: each line box is
    // font-size x line-height tall (body text 1.55, the big value 0.9) and
    // the stack is centred vertically. Barlow's ascent is 1.0 em and descent
    // 0.2 em, so a baseline sits 0.4 em below the middle of its line box.
    function cssBaseline(size, lineBox) { return lineBox / 2 + 0.4 * size }
    readonly property real labelBox: 22 * 1.55
    readonly property real bigBox: bigSize * 0.9
    readonly property real subBox: 44 * 1.55
    readonly property real stackTop: (height - (2 * labelBox + bigBox + subBox)) / 2

    Text {
        anchors.horizontalCenter: parent.horizontalCenter
        y: dial.stackTop + dial.cssBaseline(22, dial.labelBox) - baselineOffset
        text: dial.label
        font.family: Theme.fontBarlow
        font.weight: Font.Medium
        font.pixelSize: 22
        font.letterSpacing: 0.22 * 22
        color: Theme.turboLabel
    }
    Text {
        anchors.horizontalCenter: parent.horizontalCenter
        y: dial.stackTop + dial.labelBox + dial.cssBaseline(dial.bigSize, dial.bigBox)
           - baselineOffset
        text: dial.big
        font.family: Theme.fontCondensed
        font.weight: Font.DemiBold
        font.pixelSize: dial.bigSize
        font.features: ({ "tnum": 1 })
        color: dial.bigColor
    }
    Text {
        anchors.horizontalCenter: parent.horizontalCenter
        y: dial.stackTop + dial.labelBox + dial.bigBox + dial.cssBaseline(44, dial.subBox)
           - baselineOffset
        text: dial.sub
        font.family: Theme.fontCondensed
        font.weight: Font.DemiBold
        font.pixelSize: 44
        font.features: ({ "tnum": 1 })
        color: dial.subColor
    }
    Text {
        anchors.horizontalCenter: parent.horizontalCenter
        y: dial.stackTop + dial.labelBox + dial.bigBox + dial.subBox
           + dial.cssBaseline(22, dial.labelBox) - baselineOffset
        text: dial.unit
        font.family: Theme.fontBarlow
        font.weight: Font.Medium
        font.pixelSize: 22
        font.letterSpacing: 0.18 * 22
        color: Theme.turboLabel
    }
}
