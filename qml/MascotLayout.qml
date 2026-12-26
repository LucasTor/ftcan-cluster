import QtQuick

// Mascot view: the character slot is the hero, dead centre
// (Mascot.qml — neutral off boost, happy on boost, alert under a red
// blinking tell-tale), inside a boost charge ring. Two digital wings flank it:
//   left  — RPM number + GEAR (the gear box doubles as the shift lamp),
//           shift LEDs over a segmented RPM bar with the redline, then SPEED
//   right — BOOST + LAMBDA, then a 3x3 grid of vitals
// Presentation only: every threshold comes from the bridge (sensors.thr,
// sensors.lambda_state, the tell-tale verdicts) or mirrors the other layouts.
// The media toast keeps its default bottom-left strip (y 676..716): nothing
// here reaches below y = 662.
Item {
    id: layout
    anchors.fill: parent

    // "—" everywhere (bars empty, LEDs dark, no warn colours) during the boot
    // intro and while CAN is stale — same rule as StatTile
    readonly property bool showing: sensors.live && !sensors.can_stale

    // rpm scale: same numbers as the street gauge / the detail LEDs
    readonly property real maxRpm: sensors.dial.maxRpm
    readonly property real redlineRpm: 5500
    readonly property real shiftRpm: sensors.thr.shift_rpm        // 6000
    readonly property real ledStart: sensors.thr.shift_start_rpm  // 3500
    // what the rpm bar and its LEDs draw: the boot self-test's sweep until
    // that is done, then the engine. The shift indication (strobe, gear box)
    // is for live data only -- the self-test lights solid.
    readonly property real rpm: !introDone ? introPos * maxRpm
                                : showing ? sensors.rpm : 0
    readonly property bool shifting: showing && sensors.rpm >= shiftRpm

    readonly property real boost: Math.max(0, sensors.map)
    readonly property bool overBoost: showing && sensors.map > sensors.thr.boost_warn
    readonly property string lam: showing ? sensors.lambda_state : ""

    readonly property real egtMax: Math.max(sensors.egt1, sensors.egt2,
                                            sensors.egt3, sensors.egt4)
    readonly property bool egtActive: egtMax > Theme.egtActiveMin

    // boot self-test, like every other layout (the pattern, comments and
    // traps are TurboLayout's): on the shared intro timing the rpm bar with
    // its LEDs and the boost ring run 0 -> full scale -> 0, and the
    // character goes through its clip with them, rest pose -> boost pose ->
    // rest. The numbers stay blank until the data is live. It finishes on
    // its own clock; only a slot on screen during boot plays it, and while
    // the slot is hidden it stops back at 0.
    property real introPos: 0          // 0..1 through the sweep
    property bool introDone: false
    // The hand-over to live data. When the sweep ends with the engine data
    // already there (a slow start, or a slot shown late during boot), the
    // bar and the ring go from the sweep's 0 to the live value in that same
    // moment, and that step has to ease like any other: so their smoothing
    // is switched on by a flag of its own, set BEFORE introDone changes what
    // they draw. (Bound to introDone itself the Behaviors were still off
    // when the value changed: a one-frame jump.) The character does its
    // part in Mascot.qml: it walks up from the rest pose the sweep ended on.
    property bool introSmooth: false
    function introEnd() {
        introSmooth = true
        introDone = true
    }
    SequentialAnimation {
        id: introSweep
        running: layout.visible && !layout.introDone
        onRunningChanged: if (!running) {
            layout.introPos = 0
            if (sensors.live) layout.introEnd()
        }
        onFinished: layout.introEnd()
        PauseAnimation { duration: sensors.intro.pause }
        NumberAnimation { target: layout; property: "introPos"; to: 1
            duration: sensors.intro.sweep; easing.type: Easing.OutCubic }
        PauseAnimation { duration: sensors.intro.dialHold }
        NumberAnimation { target: layout; property: "introPos"; to: 0
            duration: sensors.intro.back; easing.type: Easing.OutCubic }
    }
    Connections {   // (the bridge's first tick also announces live = false)
        target: sensors
        function onLiveChanged() {
            if (sensors.live && !introSweep.running) layout.introEnd()
        }
    }

    // a tell-tale's own verdict (decisions.compute_pills), so a readout can
    // never disagree with the icon above it
    function pillOn(key) {
        const v = sensors.pill_active[key]
        return v !== undefined && v !== false && v !== 0
    }

    // shared strobe phase for the shift indication (LEDs, bar, gear box):
    // 133 ms like the detail layout's LEDs; idle unless this layout is on
    // screen and at the shift point
    property bool flashOn: true
    Timer {
        interval: 133; repeat: true
        running: layout.visible && layout.shifting
        onTriggered: layout.flashOn = !layout.flashOn
        onRunningChanged: if (!running) layout.flashOn = true
    }

    // ---- grid (screen px): two 600 px wings, hairline rules every 126 px ----
    readonly property int leftX: 48          // left wing 48..648
    readonly property int rightX: 1272       // right wing 1272..1872
    readonly property int wingW: 600
    readonly property int rowTop: 122        // big-number row
    readonly property int rule1: 284
    readonly property int rule2: 410
    readonly property int rule3: 536
    readonly property color blankTint: Theme.labelDim   // the "—" of a blank readout

    component Rule: Rectangle {
        width: layout.wingW
        height: 1
        color: Theme.hairline
    }

    // A primary readout: mono caption, big display digits, and a small tag
    // under them (the unit, or a verdict in its status colour). All three are
    // placed by baseline so different sizes share one line.
    component Primary: Item {
        id: prim
        property string label: ""
        property string value: ""
        property color tint: Theme.gaugeCenter
        property int size: 108
        property int digitBase: 115       // digit baseline, px below the top
        property string tag: ""
        property color tagTint: Theme.unitDim
        property int tagBase: 144         // tag baseline, px below the top
        width: 288
        height: 150
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.baseline: parent.top
            anchors.baselineOffset: 18
            text: prim.label
            font.family: Theme.fontMono
            font.pixelSize: 24
            color: Theme.labelAccent
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.baseline: parent.top
            anchors.baselineOffset: prim.digitBase
            text: layout.showing ? prim.value : "—"
            font.family: Theme.fontBold
            font.bold: true
            font.pixelSize: prim.size
            color: layout.showing ? prim.tint : layout.blankTint
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.baseline: parent.top
            anchors.baselineOffset: prim.tagBase
            text: prim.tag
            font.family: Theme.fontMono
            font.pixelSize: 20
            color: prim.tagTint
        }
    }

    // =================== centre: the hero ===================
    // ring first, so the slot's artwork always draws over it
    MascotRing {
        id: boostRing
        x: 960 - width / 2
        y: 378 - height / 2
        radius: 270
        value: layout.introDone ? layout.boost
                                : layout.introPos * boostRing.maxValue
        warnFrom: sensors.thr.boost_warn
        active: layout.showing || !layout.introDone
        smoothed: layout.introSmooth
    }
    Mascot {
        x: 710; y: 128
        width: 500; height: 500
        selfTest: layout.introDone ? -1 : layout.introPos
    }

    // =================== left wing ===================
    Primary {
        x: layout.leftX; y: layout.rowTop
        label: "RPM"
        // nearest 10: the last digit of a raw 30 Hz rpm is only noise
        value: (Math.round(sensors.rpm / 10) * 10).toString()
        tint: layout.shifting ? Theme.gaugeShiftText
            : sensors.rpm > layout.redlineRpm ? Theme.gaugeRedline
            : Theme.gaugeCenter
    }

    // gear, doubling as the shift lamp: at the shift point the caption reads
    // SHIFT and the box strobes red in step with the LEDs and the bar
    Text {
        x: layout.leftX + 312; width: 288
        horizontalAlignment: Text.AlignHCenter
        anchors.baseline: parent.top
        anchors.baselineOffset: layout.rowTop + 18
        text: layout.shifting ? "SHIFT" : "GEAR"
        font.family: Theme.fontMono
        font.pixelSize: 24
        color: layout.shifting ? Theme.gaugeShiftText : Theme.labelAccent
    }
    Rectangle {
        id: gearBox
        readonly property bool lit: layout.shifting && layout.flashOn
        x: layout.leftX + 312 + 69; y: layout.rowTop + 33
        width: 150; height: 98
        radius: 12
        color: lit ? Theme.gaugeShiftFlash : "transparent"
        border.width: 2
        border.color: layout.shifting ? Theme.gaugeShiftFlash : Theme.hairline
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.baseline: parent.top
            anchors.baselineOffset: 82
            text: layout.showing ? sensors.gear_label : "—"
            font.family: Theme.fontBold
            font.bold: true
            font.pixelSize: 108
            color: !layout.showing ? layout.blankTint
                 : gearBox.lit ? Theme.alarmText : Theme.gaugeCenter
        }
    }

    Rule { x: layout.leftX; y: layout.rule1 }

    MascotTach {
        x: layout.leftX; y: layout.rule1 + 20
        rpm: layout.rpm
        maxRpm: layout.maxRpm
        redlineFrom: layout.redlineRpm
        shiftRpm: layout.shiftRpm
        ledStart: layout.ledStart
        flashOn: layout.flashOn
        smoothed: layout.introSmooth
    }

    Rule { x: layout.leftX; y: layout.rule2 }

    Primary {
        x: layout.leftX; y: layout.rule2 + 23
        width: layout.wingW
        label: "SPEED"
        size: 200
        digitBase: 173
        tag: "KM/H"
        tagBase: 199
        value: Math.round(sensors.wheel_speed_fl_kmh).toString()
    }

    // =================== right wing ===================
    Primary {
        x: layout.rightX; y: layout.rowTop
        label: "BOOST"
        tag: "BAR"
        value: layout.boost.toFixed(2)
        tint: layout.overBoost ? Theme.ttRed : Theme.boostNormal
    }
    Primary {
        id: lambdaReadout
        x: layout.rightX + 312; y: layout.rowTop
        label: "LAMBDA"
        value: sensors.lambda_state === "hi" ? "HI"   // wideband 9.999 = no sensor
             : sensors.lambda_afr.toFixed(2)
        tint: layout.lam === "lean" ? Theme.ttRed
            : layout.lam === "rich" ? Theme.ttAmber
            : Theme.boostNormal
        // the mixture verdict, only when there is one
        tag: layout.lam === "lean" ? "LEAN" : layout.lam === "rich" ? "RICH" : ""
        tagTint: lambdaReadout.tint
    }

    Rule { x: layout.rightX; y: layout.rule1 }

    // vitals: static cells, one binding per sensor. Row 1 is the critical
    // trio (the readouts behind the blinking oil / temp / EGT tell-tales).
    MascotVital {
        x: layout.rightX; y: layout.rule1 + 24
        label: "OIL PRESS"; unit: "BAR"
        active: layout.showing
        value: sensors.oil_pressure_bar.toFixed(1)
        warn: layout.pillOn("oil")
    }
    MascotVital {
        x: layout.rightX + 208; y: layout.rule1 + 24
        label: "ENGINE TEMP"; unit: "°C"
        active: layout.showing
        value: Math.round(sensors.engine_temp).toString()
        warn: sensors.engine_temp > sensors.thr.temp_warn
    }
    MascotVital {
        x: layout.rightX + 416; y: layout.rule1 + 24
        label: "EGT MAX"; unit: "°C"      // hottest of the four cylinders
        active: layout.showing && layout.egtActive
        value: Math.round(layout.egtMax).toString()
        warn: layout.egtMax > sensors.thr.egt_hot
    }

    Rule { x: layout.rightX; y: layout.rule2 }

    MascotVital {
        x: layout.rightX; y: layout.rule2 + 24
        label: "FUEL PRESS"; unit: "BAR"
        active: layout.showing
        value: sensors.fuel_pressure_bar.toFixed(1)
    }
    MascotVital {
        x: layout.rightX + 208; y: layout.rule2 + 24
        label: "OIL TEMP"; unit: "°C"
        active: layout.showing
        value: Math.round(sensors.oil_temp).toString()
        warn: sensors.oil_temp > 120
    }
    MascotVital {
        x: layout.rightX + 416; y: layout.rule2 + 24
        label: "INTAKE TEMP"; unit: "°C"
        active: layout.showing
        value: Math.round(sensors.air_temp).toString()
        warn: sensors.air_temp > sensors.thr.iat_warn
        warnColor: Theme.ttAmber
    }

    Rule { x: layout.rightX; y: layout.rule3 }

    MascotVital {
        x: layout.rightX; y: layout.rule3 + 24
        label: "BATTERY"; unit: "V"
        active: layout.showing
        value: sensors.battery.toFixed(1)
        // the bridge's verdict (decisions.channel_levels, as on the turbo
        // layouts): 0.0 V is "no reading yet", not a flat battery, and the
        // dip while cranking is not one either
        warn: sensors.levels.battery === 2
    }
    MascotVital {
        x: layout.rightX + 208; y: layout.rule3 + 24
        label: "FUEL LEVEL"; unit: "%"
        active: layout.showing
        value: Math.round(sensors.fuel_level).toString()
        warn: layout.pillOn("fuel")
    }
    MascotVital {
        x: layout.rightX + 416; y: layout.rule3 + 24
        label: "ETHANOL"
        active: layout.showing
        value: "E" + Math.round(sensors.ethanol)
    }
}
