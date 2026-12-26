import QtQuick
import QtQuick.Shapes

// Boost "charge ring" around the mascot slot: a hairline circle on which two
// arcs climb symmetrically from the bottom as boost builds and close at the
// top at full scale. The stretch past the warn point is marked red (like the
// RPM bar's redline) and the charge turns status-red inside it.
// Abstract geometry only — the character is whatever the slot shows.
Item {
    id: ring
    property real value: 0          // boost, bar
    property real maxValue: 2.0     // full circle (same range as the detail tile)
    property real warnFrom: 0       // red zone start, bar (sensors.thr.boost_warn)
    property bool active: true      // false = blank state: the ring sits empty
    property bool smoothed: true    // false: follow the value exactly (boot sweep)
    property real radius: 270       // arc centreline

    width: 2 * radius + 48
    height: width

    readonly property real c: width / 2
    readonly property real warnFrac: Math.max(0, Math.min(1, warnFrom / maxValue))
    readonly property real target: active
        ? Math.max(0, Math.min(1, value / maxValue)) : 0
    // a short Behavior smooths the 30 Hz steps (no per-frame timer); see
    // MascotTach for why the boot sweep goes round it
    property real frac: target
    Behavior on frac {
        enabled: ring.visible && ring.smoothed   // a hidden layout animates nothing
        NumberAnimation { duration: 140 }
    }
    readonly property bool over: frac > warnFrac
    readonly property real inRange: Math.min(frac, warnFrac)

    // Arcs are measured from the bottom of the ring (PathAngleArc 90 deg),
    // half the range up each side.
    component Arc: PathAngleArc {
        centerX: ring.c; centerY: ring.c
        radiusX: ring.radius; radiusY: ring.radius
    }

    // hairline track
    Rectangle {
        anchors.centerIn: parent
        width: 2 * ring.radius + 2
        height: width
        radius: width / 2
        color: "transparent"
        border.width: 2
        border.color: Theme.hairline
    }

    // red zone (warn point .. full scale), centred on the top of the ring
    Shape {
        anchors.fill: parent
        visible: ring.warnFrac > 0 && ring.warnFrac < 1
        ShapePath {
            strokeWidth: 3
            strokeColor: Theme.gaugeRedline
            fillColor: "transparent"
            capStyle: ShapePath.FlatCap
            Arc {
                startAngle: 270 - (1 - ring.warnFrac) * 180
                sweepAngle: 2 * (1 - ring.warnFrac) * 180
            }
        }
    }

    // soft halo under the charge
    Shape {
        anchors.fill: parent
        visible: ring.frac > 0.004
        ShapePath {
            strokeWidth: 24
            strokeColor: ring.over
                ? Qt.rgba(Theme.ttRed.r, Theme.ttRed.g, Theme.ttRed.b, 0.15)
                : Qt.rgba(Theme.boostNormal.r, Theme.boostNormal.g,
                          Theme.boostNormal.b, 0.15)
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            Arc {
                startAngle: 90 - ring.frac * 180
                sweepAngle: 2 * ring.frac * 180
            }
        }
    }

    // charge past the warn point: status red (full brightness), one arc a side
    Shape {
        anchors.fill: parent
        visible: ring.over
        ShapePath {
            strokeWidth: 8
            strokeColor: Theme.ttRed
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            Arc {
                startAngle: 90 + ring.warnFrac * 180
                sweepAngle: Math.max(0.1, (ring.frac - ring.warnFrac) * 180)
            }
        }
        ShapePath {
            strokeWidth: 8
            strokeColor: Theme.ttRed
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            Arc {
                startAngle: 90 - ring.warnFrac * 180
                sweepAngle: -Math.max(0.1, (ring.frac - ring.warnFrac) * 180)
            }
        }
    }

    // charge in range: Azul Boreal, one arc centred on the bottom (drawn over
    // the red arcs' inner caps so the colour changes on a clean line)
    Shape {
        anchors.fill: parent
        visible: ring.frac > 0.004
        ShapePath {
            strokeWidth: 8
            strokeColor: Theme.boostNormal
            fillColor: "transparent"
            capStyle: ring.over ? ShapePath.FlatCap : ShapePath.RoundCap
            Arc {
                startAngle: 90 - ring.inRange * 180
                sweepAngle: 2 * ring.inRange * 180
            }
        }
    }
}
