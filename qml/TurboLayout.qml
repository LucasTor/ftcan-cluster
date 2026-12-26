import QtQuick

// "Turbo Dash" — the owner's grid race dash (Claude Design mockup of the same
// name), ported at one design pixel per screen pixel. Rows: a 16-segment
// shift light, an alert banner, then the main grid — GEAR | RPM + SPEED |
// BOOST and LAMBDA big tiles | six channel tiles (2 x 3).
//
// Re-fit: the mockup starts at y=0, but y 0..72 is the global overlay band
// (Main.qml draws wifi, tell-tales and clock over every layout), so the rows
// start at 72 / 132 / 184 — shift light 60 px and banner 52 px (mockup 64/56)
// — and the main grid gets 536 px instead of 600. Column widths are the
// mockup's. Inside each cell, whatever the mockup pins to the top keeps its
// distance from the cell top and whatever it pins to the bottom (flex
// margin-top:auto / space-between) keeps its distance from the cell bottom;
// only the free space between them shrank, so every type size survives.
//
// Text sits on baselines precomputed from the mockup's CSS: Barlow Condensed
// has ascent 1.0 em / descent 0.2 em, so a CSS line box of height L at top T
// puts the baseline at T + L/2 + 0.4 em. Every Text below is placed with
// `y: <baseline> - baselineOffset`.
//
// All colour states come from the bridge (sensors.levels / alert_* / thr —
// the car's thresholds in decisions.py), never from the mockup's demo numbers.
// Night: status colours (warn/crit fills, lit shift segments, the banner)
// stay full-brightness; everything informational goes through Theme.d().
Item {
    id: layout
    anchors.fill: parent

    // readouts are trustworthy: past the boot intro and CAN not stale
    readonly property bool showing: sensors.live && !sensors.can_stale
    readonly property var lv: sensors.levels
    readonly property real shiftRpm: sensors.thr.shift_rpm          // 6000
    readonly property real startRpm: sensors.thr.shift_start_rpm    // 3500
    // rpm bar full scale: shift point + 1000, up to the next whole 1000 (7000)
    readonly property int scaleRpm: Math.ceil((shiftRpm + 1000) / 1000) * 1000
    readonly property real segStep: (shiftRpm - startRpm) / 16
    readonly property bool over: showing && sensors.rpm >= shiftRpm
    readonly property bool near: showing && sensors.rpm >= shiftRpm * 0.92
    readonly property real egtMax: Math.max(sensors.egt1, sensors.egt2,
                                            sensors.egt3, sensors.egt4)

    // boot self-test (the mockup has none; every other layout sweeps): the
    // rpm bar and shift light run 0 -> full scale -> 0 on the shared intro
    // timing (see BigDial.qml). It finishes on its own clock, like BigDial:
    // the bridge's live flip is timed from bridge construction, the sweep
    // from scene load, so stopping it at `live` would cut it short (or skip
    // it) whenever QML loads slowly — the tail overlaps live data instead.
    // Only a slot on screen during boot plays it: a slot hidden when live
    // flips (or hidden after it) is done for good. While the slot is hidden
    // it stops back at 0, so a re-show during boot starts the sweep clean.
    property real introRpm: 0
    property bool introDone: false
    SequentialAnimation {
        id: introSweep
        running: layout.visible && !layout.introDone
        onRunningChanged: if (!running) {
            layout.introRpm = 0
            if (sensors.live) layout.introDone = true
        }
        onFinished: layout.introDone = true
        PauseAnimation { duration: sensors.intro.pause }
        NumberAnimation { target: layout; property: "introRpm"; to: layout.scaleRpm
            duration: sensors.intro.sweep; easing.type: Easing.OutCubic }
        PauseAnimation { duration: sensors.intro.dialHold }
        NumberAnimation { target: layout; property: "introRpm"; to: 0
            duration: sensors.intro.back; easing.type: Easing.OutCubic }
    }
    Connections {   // (the bridge's first tick also announces live = false)
        target: sensors
        function onLiveChanged() {
            if (sensors.live && !introSweep.running) layout.introDone = true
        }
    }
    // what the rpm bar and shift light draw: the sweep until it is done,
    // then the engine once live (the bridge already zeroes rpm while CAN is
    // stale). Keyed on introDone, not introSweep.running: an animation's
    // `running` changes without a signal while the scene is still being
    // built, so a binding on it can stay stuck on the sweep branch.
    readonly property real shownRpm: introDone ? (sensors.live ? sensors.rpm : 0)
                                               : introRpm

    // over the shift point the shift light and the gear cell blink at the
    // mockup's 90 ms; live data only (the self-test lights solid)
    property bool blinkOn: true
    Timer {
        interval: 90; repeat: true
        running: layout.visible && layout.over
        onTriggered: layout.blinkOn = !layout.blinkOn
        onRunningChanged: if (!running) layout.blinkOn = true
    }

    // boost with an explicit sign, rounded first: toFixed keeps the sign of
    // e.g. -0.004 ("-0.00"), so a reading hovering at atmospheric would flip
    // between "-0.00" and "+0.00"; the rounded -0 formats as "+0.00"
    function boostText(v) {
        const r = Math.round(v * 100) / 100
        return (r >= 0 ? "+" : "") + r.toFixed(2)
    }

    // ---- building blocks ----

    // the mockup sets tabular-nums on its root, so every text gets tnum
    component Caption: Text {       // labels / units: Barlow Condensed Regular
        font.family: Theme.fontCondensed
        font.weight: Font.Normal
        font.pixelSize: 24
        font.features: ({ "tnum": 1 })
        color: Theme.turboLabel
    }
    component Readout: Text {       // values: Barlow Condensed SemiBold
        font.family: Theme.fontCondensed
        font.weight: Font.DemiBold
        font.features: ({ "tnum": 1 })
        color: Theme.turboPaper
    }
    component Hairline: Rectangle { color: Theme.turboHairline }

    // a status cell (the mockup's paint(lvl)): crit = red fill, white text;
    // warn = amber fill, ink text; ok = no fill, paper value, blue labels.
    // CSS border-box hairlines on the right and bottom edges.
    component Tile: Rectangle {
        id: tile
        property int level: 0
        readonly property color fg: level === 2 ? Theme.turboOnCrit
                                  : level === 1 ? Theme.turboInk : Theme.turboPaper
        readonly property color lab: level === 2 ? Theme.turboOnCrit
                                   : level === 1 ? Theme.turboInk : Theme.turboLabel
        color: level === 2 ? Theme.turboCrit
             : level === 1 ? Theme.turboWarn : "transparent"
        Hairline { x: tile.width - 1; width: 1; height: tile.height }
        Hairline { y: tile.height - 1; width: tile.width; height: 1 }
    }

    // BOOST / LAMBDA: label + sub caption at the top (padding 18/28); the
    // 150 px value, its unit and a 14 px bar pinned to the bottom
    component BigTile: Tile {
        id: big
        property string label
        property string sub
        property string value
        property string unit
        property real frac: 0       // bar fill, 0..1
        // value-row baseline: bottom padding 18 + border 1, bar 14, gap 12,
        // then the row's descent — the unit's 30 px line box, or 0.025 em of
        // the value's own when there is no unit (an empty CSS flex item has
        // no baseline below it: LAMBDA's value sits 7.5 px lower than BOOST's)
        readonly property real base: height - 45 - (unit !== "" ? 11.25 : 3.75)
        width: 430
        Caption {
            x: 28; y: 46.2 - baselineOffset
            text: big.label
            font.letterSpacing: 3.84    // .16em
            color: big.lab
        }
        Caption {
            x: big.width - 29 - width; y: 46.2 - baselineOffset
            text: big.sub
            font.letterSpacing: 1.44    // .06em
            color: big.lab
        }
        Caption {
            id: bigUnit
            x: big.width - 29 - width; y: big.base - baselineOffset
            text: big.unit
            font.pixelSize: 30
            color: big.lab
        }
        Readout {
            x: bigUnit.x - 12 - width; y: big.base - baselineOffset
            text: big.value
            font.pixelSize: 150
            color: big.fg
        }
        Rectangle {
            x: 28; y: big.height - 33
            width: big.width - 57; height: 14
            color: "transparent"
            border.width: 1
            border.color: Theme.turboOutline
            Rectangle {
                x: 1; y: 1; height: 12
                width: (parent.width - 2) * big.frac
                color: big.level > 0 ? big.fg : Theme.turboSteel
            }
        }
    }

    // one of the six channel tiles: label top-left (padding 14/22), 88 px
    // value + unit bottom-right
    component ChannelTile: Tile {
        id: ch
        property string label
        property string value
        property string unit
        // bottom padding 14 + border 1, then the 26 px unit line box's descent
        readonly property real base: height - 24.75
        width: 260
        Caption {
            x: 22; y: 42.2 - baselineOffset
            text: ch.label
            font.letterSpacing: 3.36    // .14em
            color: ch.lab
        }
        Caption {
            id: chUnit
            x: ch.width - 23 - width; y: ch.base - baselineOffset
            text: ch.unit
            font.pixelSize: 26
            color: ch.lab
        }
        Readout {
            x: chUnit.x - 8 - width; y: ch.base - baselineOffset
            text: ch.value
            font.pixelSize: 88
            color: ch.fg
        }
    }

    // ---- the dash ----

    Rectangle {     // background, overlay band included
        anchors.fill: parent
        color: Theme.turboBg
    }
    // bottom edge of the overlay band (not in the mockup — it frames the
    // tell-tale row like every other row's border)
    Hairline { y: 71; width: 1920; height: 1 }

    // shift light, y 72..132: 16 segments (padding 10/16, gap 8) lighting
    // from shift_start_rpm in 16 equal steps up to the shift point — steel,
    // then amber, then red; all blink red over the shift point. Edges
    // rounded to whole pixels to stay crisp (the 118.5 px pitch / 110.5 px
    // width would land on half pixels and blur).
    Repeater {
        model: 16
        delegate: Rectangle {
            readonly property real x0: 16 + index * 118.5
            readonly property color litColor: index < 9 ? Theme.turboShift
                                            : index < 13 ? Theme.turboWarn : Theme.turboCrit
            x: Math.round(x0); y: 82
            width: Math.round(x0 + 110.5) - x; height: 39
            color: layout.over ? (layout.blinkOn ? Theme.turboCrit : Theme.turboSegOff)
                 : layout.shownRpm >= layout.startRpm + index * layout.segStep
                   ? litColor : Theme.turboSegOff
            // the translucent edge as an overlay: a Rectangle's own border
            // sits beside its fill (over the background), whereas the CSS
            // border paints over the segment's colour — a lit segment's
            // edge is a light tint of it, not a dark rim
            Rectangle {
                anchors.fill: parent
                color: "transparent"
                border.width: 1
                border.color: Theme.turboSegEdge
            }
        }
    }
    Hairline { y: 131; width: 1920; height: 1 }

    // alert banner, y 132..184: every critical channel (red, CRITICAL) or,
    // with none, every warning (amber, WARNING), spelled by the bridge.
    // When calm it doubles as the media-toast slot (the global bottom toast
    // is hidden here — this layout has no free strip along its bottom edge).
    Rectangle {
        id: banner
        y: 132; width: 1920; height: 52
        readonly property int level: sensors.alert_level
        readonly property color fg: level === 2 ? Theme.turboOnCrit : Theme.turboInk
        color: level === 2 ? Theme.turboCrit
             : level === 1 ? Theme.turboWarn : "transparent"
        Hairline { y: 51; width: 1920; height: 1 }

        // 51 px content box centred at 25.5: baselines at 25.5 + 0.4 em.
        // The whole banner is SemiBold in the mockup, tag included.
        Readout {
            id: tag
            x: 24; y: 34.3 - baselineOffset
            visible: banner.level > 0
            text: banner.level === 2 ? "CRITICAL" : "WARNING"
            font.pixelSize: 22
            font.letterSpacing: 3.08    // .14em
            color: banner.fg
            opacity: 0.8
        }
        Readout {
            x: tag.x + tag.width + 24; y: 40.7 - baselineOffset
            width: 1920 - 24 - x
            visible: banner.level > 0
            text: sensors.alert_text
            elide: Text.ElideRight      // the mockup clips; never overflow
            font.pixelSize: 38
            font.letterSpacing: 1.52    // .04em
            color: banner.fg
        }

        // now playing: cover (or the placeholder disc) in the tag's place,
        // TITLE · ARTIST in the banner's type. An alert always wins the slot.
        Item {
            id: np
            anchors.fill: parent
            visible: banner.level === 0 && sensors.toast_alpha > 0.01
            opacity: sensors.toast_alpha
            readonly property bool hasArtist: sensors.toast_line2 !== ""
            // natural widths via TextMetrics (an eliding Text's implicitWidth
            // depends on its width -> binding loop); the title gets the room
            // first, the artist at least 35% of the line if it needs it
            TextMetrics { id: mTitle; font: npTitle.font; text: npTitle.text }
            TextMetrics { id: mArtist; font: npArtist.font; text: npArtist.text }
            readonly property real avail: 1920 - 24 - npTitle.x
            readonly property real sepW: hasArtist ? npSep.width : 0
            readonly property real titleW: Math.min(Math.ceil(mTitle.advanceWidth),
                avail - (hasArtist ? sepW + Math.min(Math.ceil(mArtist.advanceWidth),
                                                     avail * 0.35) : 0))
            readonly property real artistW: Math.min(Math.ceil(mArtist.advanceWidth),
                                                     avail - titleW - sepW)

            Rectangle {
                id: art
                x: 24; y: 8; width: 36; height: 36
                color: Theme.turboSegOff
                border.width: 1
                border.color: Theme.turboSegEdge
                Image {
                    id: cover
                    anchors.fill: parent
                    anchors.margins: 1
                    source: sensors.track_art_path
                            ? "file://" + sensors.track_art_path : ""
                    fillMode: Image.PreserveAspectCrop
                    asynchronous: true
                    visible: status === Image.Ready
                }
                Text {
                    anchors.centerIn: parent
                    visible: !cover.visible
                    text: String.fromCodePoint(sensors.media_art_icon)
                    font.family: Theme.fontIcons
                    font.pixelSize: 24
                    color: Theme.turboLabel
                }
            }
            // the line in the design's calm-banner foreground (paper at 45%;
            // the artist's blue at the same 45% stays a step below the
            // title): quiet next to an alert in the same 38 px type
            Item {
                anchors.fill: parent
                opacity: 0.45
                Readout {
                    id: npTitle
                    x: art.x + art.width + 24; y: 40.7 - baselineOffset
                    width: np.titleW
                    elide: Text.ElideRight
                    text: sensors.toast_line1.toUpperCase()
                    font.pixelSize: 38
                    font.letterSpacing: 1.52
                }
                Readout {
                    id: npSep
                    x: npTitle.x + npTitle.contentWidth; y: 40.7 - baselineOffset
                    visible: np.hasArtist
                    text: " · "             // the banner's entry separator
                    font.pixelSize: 38
                    color: Theme.turboLabel
                }
                Readout {
                    id: npArtist
                    x: npSep.x + npSep.width; y: 40.7 - baselineOffset
                    width: np.artistW
                    visible: np.hasArtist
                    elide: Text.ElideRight
                    text: sensors.toast_line2.toUpperCase()
                    font.pixelSize: 38
                    font.letterSpacing: 1.52
                    color: Theme.turboLabel
                }
            }
        }
    }

    // ---- main grid, y 184..720: columns 250 | 720 | 430 | 520 ----

    // GEAR: label + 400 px numeral, centred as one block in the cell (the
    // mockup's flex column: 37.2 px label line + 340 px numeral line); the
    // whole cell blinks red over the shift point
    Rectangle {
        id: gearCell
        y: 184; width: 250; height: 536
        // the red phase is painted like a crit tile (white text): the dimmed
        // night paper/blue would all but vanish on the full-brightness red
        readonly property bool lit: layout.over && layout.blinkOn
        color: lit ? Theme.turboCrit : "transparent"
        Hairline { x: 249; width: 1; height: gearCell.height }
        Caption {
            x: (249 - width) / 2; y: 107.6 - baselineOffset
            text: "GEAR"
            font.letterSpacing: 3.84
            color: gearCell.lit ? Theme.turboOnCrit : Theme.turboLabel
        }
        Readout {
            x: (249 - width) / 2; y: 446.6 - baselineOffset
            text: sensors.gear_label
            font.pixelSize: 400
            color: gearCell.lit ? Theme.turboOnCrit : Theme.turboPaper
        }
    }

    // RPM column, x 250..970 (content 282..937 — padding 20/32/24)
    Item {
        id: rpmCol
        x: 250; y: 184; width: 720; height: 536
        readonly property color rpmColor: layout.over ? Theme.turboCrit
                                        : layout.near ? Theme.turboWarn : Theme.turboPaper
        Hairline { x: 719; width: 1; height: rpmCol.height }

        Caption {
            x: 32; y: 48.2 - baselineOffset
            text: "RPM"
            font.letterSpacing: 3.84
        }
        Caption {
            x: 687 - width; y: 48.2 - baselineOffset
            text: "SHIFT " + layout.shiftRpm
            font.letterSpacing: 2.4     // .1em
        }
        Readout {
            x: 687 - width; y: 252.7 - baselineOffset
            text: layout.showing ? (Math.round(sensors.rpm / 10) * 10).toString() : "—"
            font.pixelSize: 230
            color: rpmCol.rpmColor
        }

        // 56 px bar, outlined; the fill turns amber near / red over the shift
        // point (during the self-test it follows the sweep). Fill, redline
        // marker and 1000-rpm ticks live in the 653 x 54 box inside the
        // outline; the marker overhangs it 6 px top and bottom.
        Rectangle {
            id: rpmBar
            x: 32; y: 278; width: 655; height: 56
            color: "transparent"
            border.width: 1
            border.color: Theme.turboOutline
            Rectangle {
                x: 1; y: 1; height: 54
                width: 653 * Math.min(1, layout.shownRpm / layout.scaleRpm)
                color: layout.shownRpm >= layout.shiftRpm ? Theme.turboCrit
                     : layout.shownRpm >= layout.shiftRpm * 0.92 ? Theme.turboWarn
                     : Theme.turboSteel
            }
            Rectangle {     // shift point (a scale mark: dims at night)
                x: 1 + Math.round(653 * layout.shiftRpm / layout.scaleRpm)
                y: -5; width: 4; height: 66
                color: Theme.d(Theme.turboCrit)
            }
            Repeater {
                model: layout.scaleRpm / 1000 - 1
                delegate: Rectangle {
                    x: 1 + Math.round(653 * (index + 1) * 1000 / layout.scaleRpm)
                    y: 1; width: 1; height: 54
                    color: Theme.turboTick
                }
            }
        }
        // tick numerals (thousands), centred under each tick
        Repeater {
            model: layout.scaleRpm / 1000 - 1
            delegate: Caption {
                x: 32 + 655 * (index + 1) * 1000 / layout.scaleRpm - width / 2
                y: 366.2 - baselineOffset
                text: index + 1
            }
        }

        // SPEED, pinned to the column bottom behind a hairline (baselines
        // and rule at the mockup's absolute y — the grid bottom didn't move)
        Hairline { x: 32; y: 407; width: 655; height: 1 }
        Caption {
            x: 32; y: 501.5 - baselineOffset
            text: "SPEED"
            font.letterSpacing: 3.84
        }
        Caption {
            id: kmh
            x: 687 - width; y: 501.5 - baselineOffset
            text: "km/h"
            font.pixelSize: 28
        }
        Readout {
            x: kmh.x - 12 - width; y: 501.5 - baselineOffset
            text: layout.showing ? Math.round(sensors.wheel_speed_fl_kmh).toString() : "—"
            font.pixelSize: 96
        }
    }

    // big tiles, x 970..1400, two 268 px rows. Bar mappings are the
    // mockup's: boost -1..+2 bar; lambda via AFR 10..16 (λ x 14.7).
    BigTile {
        x: 970; y: 184; height: 268
        level: layout.lv.boost
        label: "BOOST"
        // session peak: memory, not a live reading — "—" only before live
        // (like PeaksTile), it stays valid through a CAN dropout
        sub: "PEAK " + (sensors.live ? sensors.peak_boost.toFixed(2) : "—")
        value: layout.showing ? layout.boostText(sensors.map) : "—"
        unit: "bar"
        frac: layout.showing ? Math.max(0, Math.min(1, (sensors.map + 1) / 3)) : 0
    }
    BigTile {
        x: 970; y: 452; height: 268
        readonly property bool hi: sensors.lambda_state === "hi"  // 9.999 = no sensor
        level: layout.lv.lambda
        label: "LAMBDA"
        sub: "λ"
        value: !layout.showing ? "—" : hi ? "HI" : sensors.lambda_afr.toFixed(2)
        frac: layout.showing && !hi
              ? Math.max(0, Math.min(1, (sensors.lambda_afr * 14.7 - 10) / 6)) : 0
    }

    // channel tiles, x 1400..1920: 2 x 260 columns, rows at 184/363/541
    // (536 / 3, rounded to whole pixels)
    ChannelTile {
        x: 1400; y: 184; height: 179
        level: layout.lv.oil
        label: "OIL PRESS"; unit: "bar"
        value: layout.showing ? sensors.oil_pressure_bar.toFixed(1) : "—"
    }
    ChannelTile {
        x: 1660; y: 184; height: 179
        level: layout.lv.coolant
        label: "COOLANT"; unit: "°C"
        value: layout.showing ? Math.round(sensors.engine_temp).toString() : "—"
    }
    ChannelTile {
        x: 1400; y: 363; height: 178
        level: layout.lv.iat
        label: "INTAKE AIR"; unit: "°C"
        value: layout.showing ? Math.round(sensors.air_temp).toString() : "—"
    }
    ChannelTile {   // hottest cylinder; "—" with no EGT module / cold probes
        x: 1660; y: 363; height: 178
        level: layout.lv.egt
        label: "EGT"; unit: "°C"
        value: layout.showing && layout.egtMax > Theme.egtActiveMin
               ? Math.round(layout.egtMax).toString() : "—"
    }
    ChannelTile {   // display only: no fuel-pressure threshold exists yet
        x: 1400; y: 541; height: 179
        level: layout.lv.fuel_press
        label: "FUEL PRESS"; unit: "bar"
        value: layout.showing ? sensors.fuel_pressure_bar.toFixed(1) : "—"
    }
    ChannelTile {
        x: 1660; y: 541; height: 179
        level: layout.lv.battery
        label: "BATTERY"; unit: "V"
        value: layout.showing ? sensors.battery.toFixed(1) : "—"
    }
}
