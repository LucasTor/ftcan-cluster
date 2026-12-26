import QtQuick
import QtQuick.Shapes

// "Turbo Dash Cockpit" (the owner's Claude Design mockup): twin 270° dials —
// gear + RPM left, boost right — around a centre column of alert pill, big
// speed, lambda pill and a 3x2 grid of engine tiles. Every colour state comes
// from the bridge (sensors.levels / alert_level / thr), never the mockup's own
// demo thresholds.
//
// Re-fit vs. the mockup: y 0..72 belongs to the global overlays Main.qml
// draws on top (wifi, tell-tale row, clock), so the centre column starts
// under the tell-tale row (y 80, was 46) with its 22 px gaps tightened to
// 16, and the dials move down with it to stay centred on the column. The
// mockup's alert pill doubles as the now-playing slot (the global bottom
// toast is hidden here: no free strip along this layout's bottom edge).
Item {
    id: layout
    anchors.fill: parent

    // live engine data on screen? (boot intro / CAN gone quiet -> "—")
    readonly property bool valid: sensors.live && !sensors.can_stale
    readonly property var lv: sensors.levels

    // boot self-test (the mockup has none; every other layout sweeps): both
    // arcs run to full scale and back on the shared intro timing (see
    // BigDial.qml), the boost arc from -1 to +2 bar. It finishes on its own
    // clock, like BigDial's: the bridge's live flip is timed from bridge
    // construction, the sweep from scene load, so stopping it at `live`
    // would cut it short (or skip the return) whenever QML loads slowly —
    // the tail overlaps live data instead (the readouts go live on time).
    // Only a slot on screen during boot plays it: hidden mid-sweep it drops
    // back to 0 (and restarts clean if re-shown before live); off screen
    // once live, it is done for good.
    // The state is tracked here, not read off the animation's `running`: a
    // slot hidden at boot flips `running` during component creation, which
    // Qt does without a change signal, so a binding on it stayed stuck at
    // true (arcs pinned to the sweep's 0 for good).
    property real introK: 0
    property bool introDone: false
    SequentialAnimation {
        running: layout.visible && !layout.introDone
        onFinished: layout.introDone = true
        PauseAnimation { duration: sensors.intro.pause }
        NumberAnimation { target: layout; property: "introK"; to: 1; duration: sensors.intro.sweep; easing.type: Easing.OutCubic }
        PauseAnimation { duration: sensors.intro.dialHold }
        NumberAnimation { target: layout; property: "introK"; to: 0; duration: sensors.intro.back; easing.type: Easing.OutCubic }
    }
    onVisibleChanged: if (!visible) {
        introK = 0
        if (sensors.live) introDone = true
    }
    Connections {
        target: sensors
        // (the bridge's first tick emits every signal once, live still false)
        function onLiveChanged() { if (sensors.live && !layout.visible) layout.introDone = true }
    }

    // ---- RPM: scale, shift point, blink ----
    readonly property real shiftRpm: sensors.thr.shift_rpm              // 6000
    readonly property real startRpm: sensors.thr.shift_start_rpm        // 3500
    readonly property real nearRpm: startRpm + (shiftRpm - startRpm) * 0.7   // 5250: amber
    // full scale = the next whole 1000 at least 1000 past the shift point
    readonly property int rpmKilo: Math.ceil((shiftRpm + 1000) / 1000)  // 7
    readonly property real rpmScale: rpmKilo * 1000
    // what the RPM arc and the shift bar draw: the self-test while it plays
    // (a bulb check: they pass amber and red like the real thing, but solid
    // — only live data blinks, as on the turbo layout), then the engine
    readonly property real shownRpm: !introDone ? introK * rpmScale : valid ? sensors.rpm : 0
    readonly property bool over: shownRpm >= shiftRpm
    readonly property bool near: shownRpm >= nearRpm
    // the text readouts follow the engine only, never the sweep
    readonly property bool liveOver: valid && sensors.rpm >= shiftRpm
    readonly property bool liveNear: valid && sensors.rpm >= nearRpm

    // over-redline blink (90 ms, as designed): one timer for the arc, gear
    // and shift bar; parked on the red phase whenever it stops
    property bool blinkOn: true
    Timer {
        interval: 90; repeat: true
        running: layout.visible && layout.over && layout.introDone
        onTriggered: layout.blinkOn = !layout.blinkOn
        onRunningChanged: if (!running) layout.blinkOn = true
    }
    readonly property color blinkColor: blinkOn ? Theme.turboCrit : Theme.turboPaper

    // ---- boost: -1..+2 bar ----
    readonly property real boostLo: -1
    readonly property real boostHi: 2
    function boostFrac(v) { return (v - boostLo) / (boostHi - boostLo) }
    // levels.boost turns crit past thr.boost_warn (it has no amber stage):
    // the red zone starts there, and the self-test's fill turns red there
    readonly property real boostZone: boostFrac(sensors.thr.boost_warn)
    readonly property int boostArcLvl: !introDone ? (introK > boostZone ? 2 : 0) : lv.boost

    // ---- value formats ----
    // toFixed keeps the sign of e.g. -0.004 ("-0.00"), so a reading
    // hovering at zero (MAP at atmospheric with the engine off, a sub-zero
    // morning's IAT) would flip "-0.00"/"+0.00": a zero result loses its
    // sign. (toFixed's own rounding stays: it matches the Python-formatted
    // alert text, e.g. OVERBOOST 1.45 next to the +1.45 readout.)
    function fixed(v, decimals) {
        const t = v.toFixed(decimals)
        return Number(t) === 0 ? t.replace("-", "") : t
    }
    function boostText(v) {      // explicit sign: "+1.18" / "-0.45"
        const t = fixed(v, 2)
        return (t[0] === "-" ? "" : "+") + t
    }

    // ---- palette helpers (level 0 ok / 1 warn / 2 crit) ----
    function cardBg(lvl) { return lvl === 2 ? Theme.turboCrit : lvl === 1 ? Theme.turboWarn : Theme.cockpitCard }
    function cardFg(lvl) { return lvl === 2 ? Theme.turboOnCrit : lvl === 1 ? Theme.turboInk : Theme.turboPaper }
    function cardLab(lvl) { return lvl === 2 ? Theme.turboOnCrit : lvl === 1 ? Theme.turboInk : Theme.turboLabel }
    function statusFg(lvl) { return lvl === 2 ? Theme.turboCrit : lvl === 1 ? Theme.turboWarn : Theme.turboPaper }
    // Barlow's ascent is 1.0 em and descent 0.2 em, so a baseline sits 0.4 em
    // below the middle of its CSS line box (font-size x line-height)
    function cssBaseline(size, lineBox) { return lineBox / 2 + 0.4 * size }

    // ---- page background ----
    // The mockup's radial-gradient(120% 90% at 50% 110%, core 0%, edge 60%):
    // an ELLIPSE (rx 2304, ry 648) centred 72 px below the bottom edge.
    // Shapes' RadialGradient is circular, so it's drawn in a space stretched
    // vertically by rx/ry around the centre and squashed back by the Scale;
    // the path is the slot's rectangle in that stretched space.
    Shape {
        id: bg
        anchors.fill: parent
        readonly property real cx: 960
        readonly property real cy: 792
        readonly property real k: 648 / 2304
        transform: Scale { origin.x: bg.cx; origin.y: bg.cy; yScale: bg.k }
        ShapePath {
            strokeColor: "transparent"
            fillGradient: RadialGradient {
                centerX: bg.cx; centerY: bg.cy; centerRadius: 2304
                focalX: bg.cx; focalY: bg.cy
                GradientStop { position: 0; color: Theme.cockpitBgCore }
                GradientStop { position: 0.6; color: Theme.cockpitBgEdge }
            }
            startX: 0; startY: bg.cy - bg.cy / bg.k
            PathLine { x: 1920; y: bg.cy - bg.cy / bg.k }
            PathLine { x: 1920; y: bg.cy + (720 - bg.cy) / bg.k }
            PathLine { x: 0; y: bg.cy + (720 - bg.cy) / bg.k }
        }
    }

    // ---- centre column (x 664..1256: the 640 px between the dials less
    // the mockup's 24 px padding), boxes stacked with 16 px gaps ----
    readonly property real colX: 664
    readonly property real colW: 592
    readonly property real gap: 16
    readonly property real pillY: 80                  // 52 px pill, under the tell-tale row
    readonly property real speedY: pillY + 52 + gap   // speed line box: 190 px x .85
    readonly property real lambdaY: speedY + 190 * 0.85 + 24 * 1.55 + gap   // + KM/H line
    readonly property real gridY: lambdaY + 92 + gap  // 92 px lambda pill
    // tile: 10 pad + 19 px label line (x1.55) + 2 + 52.5 baseline-aligned
    // value row + 10 pad = 103.95 in the mockup
    readonly property real tileH: 104
    readonly property real colBottom: gridY + 2 * tileH + 10                // y ≈ 689
    readonly property real dialY: (pillY + colBottom) / 2 - 300            // centred on the column

    // ---- dials ----
    CockpitDial {
        x: 40; y: layout.dialY
        frac: layout.shownRpm / layout.rpmScale
        fillColor: layout.over ? layout.blinkColor
                 : layout.near ? Theme.turboWarn : Theme.turboLabel
        zoneFrom: layout.shiftRpm / layout.rpmScale
        divisions: layout.rpmKilo
        label: "GEAR"
        big: sensors.gear_label
        bigSize: 260
        // readout colours follow live data only (never the intro sweep)
        bigColor: layout.liveOver ? layout.blinkColor : Theme.turboPaper
        sub: layout.valid ? (Math.round(sensors.rpm / 10) * 10).toString() : "—"
        subColor: layout.liveOver ? Theme.turboCrit
                : layout.liveNear ? Theme.turboWarn : Theme.turboPaper
        unit: "RPM"
    }
    CockpitDial {
        x: 1280; y: layout.dialY
        frac: !layout.introDone ? layout.introK
            : layout.valid ? layout.boostFrac(sensors.map) : 0
        fillColor: layout.boostArcLvl ? layout.statusFg(layout.boostArcLvl) : Theme.turboLabel
        zoneFrom: layout.boostZone
        divisions: (layout.boostHi - layout.boostLo) / 0.5
        tickText: i => (layout.boostLo + i * 0.5).toFixed(1).replace(".0", "")
        label: "BOOST"
        big: layout.valid ? layout.boostText(sensors.map) : "—"
        bigSize: 150
        bigColor: layout.statusFg(layout.lv.boost)
        // session peak: memory, not a live reading — "—" only before live
        // (like PeaksTile and the turbo layout), it stays through a dropout
        sub: "PEAK " + (sensors.live ? layout.fixed(sensors.peak_boost, 2) : "—")
        subColor: Theme.cockpitPeak
        unit: "BAR"
    }

    // ---- alert pill / now-playing slot ----
    // An alert always wins the slot (red with criticals, amber with only
    // warnings, as decisions.alert_banner chose); when calm the media toast
    // borrows it, fading with the toast envelope, in the quiet card colour.
    Rectangle {
        id: pill
        readonly property int lvl: sensors.alert_level
        readonly property bool toast: lvl === 0 && sensors.toast_alpha > 0
        // the pill hugs its content with the design's 28 px padding, up to
        // the column width. Its texts get the column's room as a fixed width
        // and the pill follows their contentWidth (the ELIDED width, so a
        // cut-off line keeps 28 px on both ends instead of leaving the
        // half-glyph a character-boundary elide frees on the right).
        readonly property real room: layout.colW - 2 * 28
        x: layout.colX + (layout.colW - width) / 2
        y: layout.pillY
        width: 2 * 28 + (lvl ? alertText.contentWidth : nowPlaying.width)
        height: 52
        radius: 26
        color: layout.cardBg(lvl)
        opacity: lvl ? 1 : sensors.toast_alpha
        visible: lvl > 0 || toast

        Text {
            id: alertText
            visible: pill.lvl > 0
            x: 28
            width: pill.room
            y: 26 + 0.4 * 30 - baselineOffset
            elide: Text.ElideRight
            text: sensors.alert_text
            font.family: Theme.fontCondensed
            font.weight: Font.DemiBold
            font.pixelSize: 30
            font.letterSpacing: 0.04 * 30
            font.features: ({ "tnum": 1 })
            color: layout.cardFg(pill.lvl)
        }

        // now playing: disc glyph, title · artist (both elide; the artist
        // keeps at least 40% of the room when both are long). The boxes are
        // split from the natural widths (TextMetrics: an eliding Text's
        // implicitWidth can't size its own box without a binding loop); the
        // separator and the overall width then follow the elided widths.
        Item {
            id: nowPlaying
            visible: pill.toast
            x: 28
            height: 52
            readonly property real room: pill.room - 26 - 16
            readonly property real sepW: sep.implicitWidth
            readonly property real artistW: sensors.toast_line2 === "" ? 0
                : Math.min(mArtist.advanceWidth, Math.max(0.4 * room, room - sepW - mTitle.advanceWidth))
            readonly property real titleW: Math.min(mTitle.advanceWidth,
                room - (artistW > 0 ? sepW + artistW : 0))
            width: artistW > 0 ? artist.x + artist.contentWidth : title.x + title.contentWidth
            TextMetrics { id: mTitle; font: title.font; text: sensors.toast_line1 }
            TextMetrics { id: mArtist; font: artist.font; text: sensors.toast_line2 }

            Text {
                y: 26 - height / 2
                text: String.fromCodePoint(sensors.media_art_icon)
                font.family: Theme.fontIcons
                font.pixelSize: 26
                color: Theme.turboLabel
            }
            Text {
                id: title
                x: 26 + 16
                width: nowPlaying.titleW
                y: 26 + 0.4 * 30 - baselineOffset
                elide: Text.ElideRight
                text: sensors.toast_line1
                font.family: Theme.fontCondensed
                font.weight: Font.DemiBold
                font.pixelSize: 30
                font.letterSpacing: 0.04 * 30
                color: Theme.turboPaper
            }
            Text {
                id: sep
                visible: nowPlaying.artistW > 0
                x: title.x + title.contentWidth
                y: title.y
                text: " · "
                font: title.font
                color: Theme.turboLabel
            }
            Text {
                id: artist
                visible: nowPlaying.artistW > 0
                x: sep.x + nowPlaying.sepW
                width: nowPlaying.artistW
                y: title.y
                elide: Text.ElideRight
                text: sensors.toast_line2
                font.family: Theme.fontCondensed
                font.weight: Font.Normal
                font.pixelSize: 30
                font.letterSpacing: 0.04 * 30
                color: Theme.turboLabel
            }
        }
    }

    // ---- speed (wheel FL: the owner's trusted source) ----
    Text {
        anchors.horizontalCenter: parent.horizontalCenter
        y: layout.speedY + layout.cssBaseline(190, 190 * 0.85) - baselineOffset
        text: layout.valid ? Math.round(sensors.wheel_speed_fl_kmh).toString() : "—"
        font.family: Theme.fontCondensed
        font.weight: Font.DemiBold
        font.pixelSize: 190
        font.letterSpacing: -0.02 * 190
        font.features: ({ "tnum": 1 })
        color: Theme.turboPaper
    }
    Text {
        anchors.horizontalCenter: parent.horizontalCenter
        y: layout.speedY + 190 * 0.85 + layout.cssBaseline(24, 24 * 1.55) - baselineOffset
        text: "KM/H"
        font.family: Theme.fontBarlow
        font.weight: Font.Medium
        font.pixelSize: 24
        font.letterSpacing: 0.22 * 24
        color: Theme.turboLabel
    }

    // ---- lambda pill (sensors.lambda_afr is already λ; "HI" = no sensor) ----
    Rectangle {
        id: lambda
        readonly property int lvl: layout.lv.lambda
        x: layout.colX + (layout.colW - width) / 2
        y: layout.lambdaY
        width: 2 * 26 + lambdaRow.width
        height: 92
        radius: 12
        color: layout.cardBg(lvl)
        Row {
            id: lambdaRow
            x: 26
            spacing: 20
            Text {
                y: 46 + 0.4 * 22 - baselineOffset
                text: "LAMBDA"
                font.family: Theme.fontBarlow
                font.weight: Font.Medium
                font.pixelSize: 22
                font.letterSpacing: 0.18 * 22
                color: layout.cardLab(lambda.lvl)
            }
            Text {
                y: 46 + 0.4 * 72 - baselineOffset
                text: !layout.valid ? "—"
                    : sensors.lambda_state === "hi" ? "HI" : sensors.lambda_afr.toFixed(2)
                font.family: Theme.fontCondensed
                font.weight: Font.DemiBold
                font.pixelSize: 72
                font.features: ({ "tnum": 1 })
                color: layout.cardFg(lambda.lvl)
            }
            Text {
                y: 46 + 0.4 * 22 - baselineOffset
                text: "λ"
                font.family: Theme.fontBarlow
                font.weight: Font.Medium
                font.pixelSize: 22
                color: layout.cardLab(lambda.lvl)
            }
        }
    }

    // ---- 3x2 tile grid (10 px gaps) ----
    component Tile: Rectangle {
        id: tile
        property string label
        property string value
        property string unit
        property int lvl: 0
        property int col
        property int row
        x: layout.colX + col * (width + 10)
        y: layout.gridY + row * (layout.tileH + 10)
        width: (layout.colW - 2 * 10) / 3
        height: layout.tileH
        radius: 12
        color: layout.cardBg(lvl)
        Text {   // label: 19px line box 1.55 under the 10 px padding
            x: 16
            y: 10 + layout.cssBaseline(19, 19 * 1.55) - baselineOffset
            text: tile.label
            font.family: Theme.fontBarlow
            font.weight: Font.Medium
            font.pixelSize: 19
            font.letterSpacing: 0.12 * 19
            color: layout.cardLab(tile.lvl)
        }
        Text {   // value row 2 px below the label; 50px at line-height 1
            id: tileValue
            x: 16
            y: 10 + 19 * 1.55 + 2 + layout.cssBaseline(50, 50) - baselineOffset
            text: tile.value
            font.family: Theme.fontCondensed
            font.weight: Font.DemiBold
            font.pixelSize: 50
            font.features: ({ "tnum": 1 })
            color: layout.cardFg(tile.lvl)
        }
        Text {   // unit on the value's baseline
            x: tileValue.x + tileValue.width + 6
            y: tileValue.y + tileValue.baselineOffset - baselineOffset
            text: tile.unit
            font.family: Theme.fontBarlow
            font.weight: Font.Normal
            font.pixelSize: 20
            color: layout.cardLab(tile.lvl)
        }
    }
    // hottest cylinder; "—" below the active minimum (no EGT module / cold)
    readonly property real egtMax: Math.max(sensors.egt1, sensors.egt2, sensors.egt3, sensors.egt4)
    function fmt(v, decimals) { return layout.valid ? layout.fixed(v, decimals) : "—" }

    Tile { col: 0; row: 0; label: "OIL PRESS"; unit: "bar"; lvl: layout.lv.oil
        value: layout.fmt(sensors.oil_pressure_bar, 1) }
    Tile { col: 1; row: 0; label: "COOLANT"; unit: "°C"; lvl: layout.lv.coolant
        value: layout.fmt(sensors.engine_temp, 0) }
    Tile { col: 2; row: 0; label: "INTAKE AIR"; unit: "°C"; lvl: layout.lv.iat
        value: layout.fmt(sensors.air_temp, 0) }
    Tile { col: 0; row: 1; label: "EGT"; unit: "°C"; lvl: layout.lv.egt
        value: layout.egtMax > Theme.egtActiveMin ? layout.fmt(layout.egtMax, 0) : "—" }
    Tile { col: 1; row: 1; label: "FUEL PRESS"; unit: "bar"; lvl: layout.lv.fuel_press
        value: layout.fmt(sensors.fuel_pressure_bar, 1) }
    Tile { col: 2; row: 1; label: "BATTERY"; unit: "V"; lvl: layout.lv.battery
        value: layout.fmt(sensors.battery, 1) }

    // ---- shift bar: 6 px across the top edge (above the tell-tale band) ----
    Rectangle {
        width: parent.width
        height: 6
        color: layout.over ? (layout.blinkOn ? Theme.turboCrit : "transparent")
             : layout.near ? Theme.turboWarn : "transparent"
    }

    // ---- critical frame: 6 px inset border while anything is critical ----
    Rectangle {
        anchors.fill: parent
        visible: sensors.alert_level === 2
        color: "transparent"
        border.width: 6
        border.color: Theme.turboCrit
    }
}
