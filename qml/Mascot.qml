import QtQuick
import QtQuick.Shapes

// The mascot layout's character slot. It shows the OWNER'S OWN artwork from
// mascot/ (see mascot/README.md), resolved once at startup by mascot_art.py:
//   - an animated clip (sensors.mascot_clip): its first frame is the rest
//     pose and the pose follows the boost -- the more boost, the further
//     through the clip, the last frame at full boost
//     (sensors.mascot_frame); or
//   - one still per mood (sensors.mascot_art): neutral / happy / alert,
//     cross-faded.
// Mood and frame are decided Python-side (decisions.MascotMood / MascotPose):
// "neutral" off boost, "happy" on boost, "alert" while a blinking tell-tale
// is active (the slot then rests and a red ring pulses). This item only
// renders. With no artwork installed a plain icon-font face stands in so
// the slot is never empty.
Item {
    id: mascot
    width: 480
    height: 480

    readonly property string mood: sensors.mascot_mood
    readonly property var art: sensors.mascot_art       // {mood: url or ""}
    readonly property var clip: sensors.mascot_clip     // {count, fps, round}
    // (count is 0 or at least 2: one frame is not a clip, mascot_art.py)
    readonly property bool animated: clip.count > 1
    // the layout's boot self-test: 0..1 = show the clip that far through,
    // whatever the boost (the character goes through its motion once while
    // the gauges sweep); -1 = not testing, follow the bridge
    property real selfTest: -1
    property bool alertRing: true      // red pulse ring around the slot on alert
    property bool showHint: true       // "add your art" caption on the placeholder

    // ---- stills ----
    // a file that fails to decode (truncated copy, unsupported format) counts
    // as absent: the next best image, or the placeholder, stands in rather
    // than an empty hole
    property var failed: []
    function firstUsable(urls) {
        for (const u of urls)
            if (u !== "" && failed.indexOf(u) < 0)
                return u
        return ""
    }
    // best available still for a mood: its own file, else the nearest
    // stand-in (no alert art -> the neutral image plus the red ring). A clip
    // plays neutral and happy itself, so only alert.* applies next to one.
    function stillFor(m) {
        if (animated)
            return m === "alert" ? firstUsable([art.alert]) : ""
        if (m === "happy")
            return firstUsable([art.happy, art.neutral, art.alert])
        if (m === "alert")
            return firstUsable([art.alert, art.neutral, art.happy])
        return firstUsable([art.neutral, art.happy, art.alert])
    }
    readonly property string want: stillFor(mood)
    readonly property bool showArt: animated || want !== ""
    // distinct files only: moods sharing one image switch without a flicker
    readonly property var files: {
        const out = []
        for (const m of (animated ? ["alert"] : ["neutral", "happy", "alert"]))
            if (art[m] !== "" && out.indexOf(art[m]) < 0)
                out.push(art[m])
        return out
    }

    // ---- clip playback ----
    // The frames are cut in order rest pose -> boost pose and the bridge says
    // which one the boost calls for; `pos` walks there at the clip's own
    // frame rate, so a sudden jump in boost still plays as motion (and a
    // change of mind mid-way turns around from wherever it is).
    readonly property int target: animated
        ? Math.max(0, Math.min(clip.count - 1, sensors.mascot_frame)) : 0
    property real pos: 0
    readonly property int frame: selfTest >= 0
        ? Math.round(Math.min(1, selfTest) * Math.max(0, clip.count - 1))
        : Math.round(pos)
    onTargetChanged: play()
    onVisibleChanged: play()
    function play() {
        tween.stop()
        if (!visible || clip.fps <= 0) {    // hidden: animate nothing, just
            pos = target                    // be on the right frame when shown
            return
        }
        if (pos === target)
            return
        tween.from = pos
        tween.to = target
        tween.duration = Math.abs(target - pos) / clip.fps * 1000
        tween.start()
    }
    NumberAnimation { id: tween; target: mascot; property: "pos" }

    // the "just hit boost" pop for stills — a plain scale bump (a clip's own
    // motion is the reaction)
    onMoodChanged: if (mood === "happy" && visible && !animated) pop.restart()
    SequentialAnimation {
        id: pop
        NumberAnimation { target: stage; property: "scale"; to: 1.07
                          duration: 90; easing.type: Easing.OutQuad }
        NumberAnimation { target: stage; property: "scale"; to: 1.0
                          duration: 260; easing.type: Easing.OutBack }
    }

    Item {
        id: stage
        anchors.fill: parent

        // ---- owner artwork ----
        Item {
            anchors.fill: parent
            visible: mascot.showArt
            // artwork is informational: it dims with the night palette (it
            // sits on black, so opacity == the luminance scale Theme.d()
            // applies to every other informational colour)
            opacity: 1 - Theme.dim * 0.55

            // the clip's frames: ready-made textures, one Image each, built
            // once (the count is constant); playback only flips which one
            // is visible, so it decodes and uploads nothing
            Item {
                anchors.fill: parent
                // a round medallion sits just inside the alert ring
                anchors.margins: mascot.clip.round
                                 ? Math.round(mascot.width * 0.02) : 0
                opacity: mascot.want === "" ? 1 : 0   // an alert still covers it
                visible: mascot.animated && opacity > 0.01
                Behavior on opacity { NumberAnimation { duration: 160 } }
                Repeater {
                    model: mascot.clip.count
                    delegate: Image {
                        anchors.fill: parent
                        source: "image://mascot/" + index
                        fillMode: Image.PreserveAspectFit
                        visible: index === mascot.frame
                    }
                }
                Rectangle {   // crisp rim over a medallion's edge
                    anchors.fill: parent
                    visible: mascot.clip.round
                    radius: width / 2
                    color: "transparent"
                    border.width: 2
                    border.color: Theme.hairline
                }
            }

            // the stills: one Image per file, all loaded up front (the model
            // is constant, so the delegates are built exactly once)
            Repeater {
                model: mascot.files
                delegate: Image {
                    anchors.fill: parent
                    source: modelData
                    fillMode: Image.PreserveAspectFit
                    // decode at display size: a 4000 px source must not sit
                    // in GPU memory at full resolution (and SVGs rasterise
                    // crisply)
                    sourceSize.width: Math.ceil(mascot.width)
                    sourceSize.height: Math.ceil(mascot.height)
                    opacity: mascot.want === modelData ? 1 : 0
                    visible: opacity > 0.01
                    Behavior on opacity { NumberAnimation { duration: 160 } }
                    onStatusChanged: if (status === Image.Error)
                        mascot.failed = mascot.failed.concat([modelData])
                }
            }
        }

        // ---- placeholder (no usable artwork): icon-font faces, in Theme
        // colours (which already carry the night dim) ----
        Item {
            anchors.fill: parent
            visible: !mascot.showArt

            Shape {   // dashed "empty slot" outline (static geometry)
                anchors.fill: parent
                ShapePath {
                    strokeWidth: 2
                    strokeColor: Theme.hairline
                    fillColor: "transparent"
                    strokeStyle: ShapePath.DashLine
                    dashPattern: [6, 7]
                    PathAngleArc {
                        centerX: mascot.width / 2; centerY: mascot.height / 2
                        radiusX: mascot.width / 2 - 2
                        radiusY: mascot.height / 2 - 2
                        startAngle: 0; sweepAngle: 360
                    }
                }
            }

            component Face: Text {
                property string forMood
                anchors.centerIn: parent
                anchors.verticalCenterOffset: mascot.showHint
                    ? -mascot.height * 0.05 : 0
                font.family: Theme.fontIcons
                font.pixelSize: Math.round(mascot.height * 0.60)
                opacity: mascot.mood === forMood ? 1 : 0
                visible: opacity > 0.01
                Behavior on opacity { NumberAnimation { duration: 160 } }
            }
            // MDI emoticon-neutral-outline / -excited-outline / -frown-outline
            Face { forMood: "neutral"; text: String.fromCodePoint(0xF01F6)
                   color: Theme.labelDim }
            Face { forMood: "happy"; text: String.fromCodePoint(0xF069C)
                   color: Theme.boostNormal }
            Face { forMood: "alert"; text: String.fromCodePoint(0xF0F4D)
                   color: Theme.ttRed }

            Text {
                visible: mascot.showHint
                anchors.horizontalCenter: parent.horizontalCenter
                y: mascot.height * 0.80
                horizontalAlignment: Text.AlignHCenter
                text: "YOUR ART HERE\nmascot/ — see its README"
                lineHeight: 1.25
                font.family: Theme.fontMono
                font.pixelSize: Math.max(12, Math.round(mascot.height * 0.034))
                color: Theme.unitDim
            }
        }
    }

    // alert ring — a status colour, so it keeps full brightness at night
    Rectangle {
        id: ring
        anchors.fill: parent
        radius: width / 2
        color: "transparent"
        border.width: 6
        border.color: Theme.ttRed
        opacity: 0
        visible: opacity > 0.01
        SequentialAnimation on opacity {
            running: mascot.alertRing && mascot.mood === "alert"
                     && mascot.visible          // not while the slot is hidden
            loops: Animation.Infinite
            // stopping mid-pulse must not leave the ring lit
            onRunningChanged: if (!running) ring.opacity = 0
            NumberAnimation { to: 1.0; duration: 180 }
            PauseAnimation { duration: 220 }
            NumberAnimation { to: 0.15; duration: 180 }
            PauseAnimation { duration: 220 }
        }
    }
}
