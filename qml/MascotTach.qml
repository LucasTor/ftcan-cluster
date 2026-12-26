import QtQuick

// Tacho strip of the mascot layout's left wing: a row of shift LEDs (same
// logic as DetailLayout: green -> amber -> red filling toward the shift
// point, all flashing red at/over it) over a wide segmented RPM bar with the
// redline marked and a 0..8 scale underneath. At the shift point the whole
// bar strobes red in step with the LEDs.
// `rpm` arrives already gated by the layout (0 in the blank state), so the
// bar sits empty and the LEDs dark with no logic of their own.
Item {
    id: tach
    property real rpm: 0
    property real maxRpm: 8000
    property real redlineFrom: 5500
    property real shiftRpm: 6000
    property real ledStart: 3500
    property bool flashOn: true        // shared strobe phase (the layout's timer)
    property bool smoothed: true       // false: the bar follows rpm exactly (boot sweep)

    width: 600
    height: 92

    readonly property bool shifting: rpm >= shiftRpm
    readonly property bool strobe: shifting && flashOn
    readonly property int ledsLit: Math.round(Math.max(0, Math.min(1,
        (rpm - ledStart) / (shiftRpm - ledStart))) * 20)
    readonly property real redFrac: redlineFrom / maxRpm
    // bar position: a short Behavior smooths the 30 Hz steps (no frame
    // timer); off while hidden so a hidden layout animates nothing. A
    // Behavior starts over at every change, so a value that changes every
    // frame (the boot sweep, itself an animation) would stand still under
    // it: that one is drawn as it comes.
    property real frac: Math.max(0, Math.min(1, rpm / maxRpm))
    Behavior on frac {
        enabled: tach.visible && tach.smoothed
        NumberAnimation { duration: 110 }
    }

    // ---- shift LEDs (status colours: full brightness at night too) ----
    Repeater {
        model: 20
        delegate: Rectangle {
            readonly property real f: index / 19
            x: index * (tach.width - 18) / 19
            width: 18; height: 18; radius: 9
            color: tach.shifting ? (tach.flashOn ? Theme.gaugeShiftText
                                                 : Theme.pillOffText)
                 : index >= tach.ledsLit ? Theme.pillOffText
                 : f < 0.45 ? Theme.ttGreen
                 : f < 0.75 ? Theme.ttAmber
                 : Theme.gaugeShiftText
        }
    }

    // ---- RPM bar ----
    Item {
        id: bar
        y: 32
        width: parent.width
        height: 36

        Rectangle {   // redline marker rail above the bar
            x: bar.width * tach.redFrac
            y: -6
            width: bar.width - x
            height: 3
            color: Theme.gaugeRedline
        }
        Rectangle {   // track
            anchors.fill: parent
            color: Theme.d(Qt.rgba(0.353, 0.651, 0.918, 0.14))
        }
        Rectangle {   // track, redline zone
            x: bar.width * tach.redFrac
            width: bar.width - x
            height: parent.height
            color: Theme.d(Qt.rgba(1.0, 0.353, 0.314, 0.22))
        }
        Rectangle {   // fill up to the redline
            width: bar.width * Math.min(tach.frac, tach.redFrac)
            height: parent.height
            color: tach.strobe ? Theme.gaugeShiftFlash : Theme.boostNormal
        }
        Rectangle {   // fill inside the redline
            x: bar.width * tach.redFrac
            width: bar.width * Math.max(0, tach.frac - tach.redFrac)
            height: parent.height
            color: tach.strobe ? Theme.gaugeShiftFlash : Theme.gaugeRedline
        }
        // segment gaps every 200 rpm (a static overlay: the fill stays one
        // rectangle with one width binding)
        Repeater {
            model: 39
            delegate: Rectangle {
                x: (index + 1) * bar.width / 40 - 1
                width: 2
                height: bar.height
                color: Theme.bg
            }
        }
    }

    // ---- scale: 0..8 (x1000), redline numerals in red ----
    Repeater {
        model: 9
        delegate: Text {
            x: index * tach.width / 8 - width / 2
            anchors.baseline: tach.top
            anchors.baselineOffset: 90
            text: index
            font.family: Theme.fontMono
            font.pixelSize: 18
            color: index * 1000 >= tach.redlineFrom ? Theme.gaugeRedline
                                                    : Theme.gaugeNum
        }
    }
}
