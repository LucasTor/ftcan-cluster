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
// shows red (the slot then rests and a red ring pulses). This item only
// renders. With no artwork installed a plain icon-font face stands in so
// the slot is never empty.
// A hidden slot does nothing at all: no animation or Behavior in here starts
// unless `visible` (the item's effective visibility, its layout's included),
// and the clip's frame stays where it was -- an item changed in a hidden
// slot still makes Qt redraw the whole window.
Item {
    id: mascot
    width: 480
    height: 480

    readonly property string mood: sensors.mascot_mood
    readonly property var art: sensors.mascot_art       // {mood: url or ""}
    readonly property var clip: sensors.mascot_clip     // {count, fps, round,
                                                        //  rest_hurry}
    // (count is 0 or at least 2: one frame is not a clip, mascot_art.py)
    readonly property bool animated: clip.count > 1
    // the layout's boot self-test: 0..1 = show the clip that far through,
    // whatever the boost (the character goes through its motion once while
    // the gauges sweep); -1 = not testing, follow the bridge
    property real selfTest: -1
    readonly property bool testing: selfTest >= 0
    property bool alertRing: true      // red pulse ring around the slot on alert
    property bool showHint: true       // "add your art" caption on the placeholder

    // ---- stills ----
    // The files are decoded off the GUI thread (three 4096 px PNGs used to
    // put more than a second in front of the first frame), so each one is
    // in one of four states: not asked for yet, being decoded, in `loaded`,
    // or in `failed`.
    // a file that fails to decode (truncated copy, unsupported format) counts
    // as absent: the next best image, or the placeholder, stands in rather
    // than an empty hole
    property var failed: []
    property var loaded: []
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
    // The wanted still is on screen only once it is decoded. Until then the
    // slot shows what is under it -- the clip, or nothing -- and never
    // something else in its place: not another mood's still (only a file
    // that FAILED is stood in for) and not the placeholder face (that is for
    // "no usable artwork", which is not known while a file is loading).
    readonly property bool stillUp: want !== "" && loaded.indexOf(want) >= 0
    readonly property bool showArt: animated || want !== ""
    // distinct files only: moods sharing one image switch without a flicker
    readonly property var files: {
        const out = []
        for (const m of (animated ? ["alert"] : ["neutral", "happy", "alert"]))
            if (art[m] !== "" && out.indexOf(art[m]) < 0)
                out.push(art[m])
        return out
    }
    // All of them are loaded up front, but one at a time and the one the
    // mood wants first -- that is the one the slot is waiting for. (Handed
    // over all at once, Qt's reader takes the last one asked for first:
    // neutral, the still for the boot, came last of three.) `asked` only
    // grows: the files an Image has been given so far.
    property var asked: []
    function askNext() {
        for (const u of asked)
            if (loaded.indexOf(u) < 0 && failed.indexOf(u) < 0)
                return                  // one is being decoded: wait for it
        for (const u of [want].concat(files || []))
            if (u && asked.indexOf(u) < 0) {
                asked = asked.concat([u])
                return
            }
    }
    onWantChanged: askNext()
    onLoadedChanged: askNext()
    onFailedChanged: askNext()
    Component.onCompleted: askNext()
    // an Image reports its state: `loaded` holds exactly the files that are
    // decoded right now, `failed` every file that ever failed
    function noteStill(u, ready, error) {
        if (ready !== (loaded.indexOf(u) >= 0))
            loaded = ready ? loaded.concat([u]) : loaded.filter(x => x !== u)
        if (error && failed.indexOf(u) < 0)
            failed = failed.concat([u])
    }

    // ---- clip playback ----
    // The frames are cut in order rest pose -> boost pose and the bridge says
    // which one the boost calls for; `pos` walks there at the clip's own
    // frame rate, so a sudden jump in boost still plays as motion (and a
    // change of mind mid-way turns around from wherever it is).
    readonly property int target: animated
        ? Math.max(0, Math.min(clip.count - 1, sensors.mascot_frame)) : 0
    property real pos: 0
    readonly property int frame: testing
        ? Math.round(Math.min(1, selfTest) * Math.max(0, clip.count - 1))
        : Math.round(pos)
    // The character has to rest AT ONCE: a red blinking tell-tale, or the
    // engine data is gone. The bridge asks for the rest pose in that same tick
    // (frame 0); getting there at the clip's own rate would leave the boost
    // pose on screen for up to the clip's whole length next to the red ring,
    // or next to readouts that already show dashes. So that one move is made
    // faster, by the bridge's factor (decisions.MASCOT_REST_HURRY): still a
    // walk, not a cut. Every other move, the way back up included, keeps
    // the clip's rate.
    readonly property bool restNow: mood === "alert" || sensors.can_stale
    readonly property real restHurry: Math.max(1, clip.rest_hurry || 1)
    onTargetChanged: play()
    onRestNowChanged: play()    // the bridge may send the frame before the reason
    onTestingChanged: play()
    // Shown (again): on the right frame from the first picture on. While
    // hidden `pos` is not kept up to date -- see play().
    onVisibleChanged: {
        tween.stop()
        if (visible)
            pos = testing ? 0 : target
    }
    function play() {
        tween.stop()
        if (!visible)       // hidden: nothing moves, `pos` included (a frame
            return          // flipped in there would redraw the window)
        if (testing) {      // the self-test shows its own frames. `pos` waits
            pos = 0         // on the rest pose, where the self-test ends, so
            return          // the walk to the live pose starts from there
        }
        if (clip.fps <= 0) {
            pos = target
            return
        }
        if (pos === target)
            return
        const rate = clip.fps * (restNow && target === 0 ? restHurry : 1)
        tween.from = pos
        tween.to = target
        tween.duration = Math.abs(target - pos) / rate * 1000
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
                opacity: mascot.stillUp ? 0 : 1   // an alert still covers it
                visible: mascot.animated && opacity > 0.01
                Behavior on opacity {
                    enabled: mascot.visible
                    NumberAnimation { duration: 160 }
                }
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

            // the stills: one Image per file (the model is constant, so
            // the delegates are built exactly once), decoded on Qt's
            // image-reader thread in the order askNext() hands them out --
            // the scene and the first frame do not wait for them
            Repeater {
                model: mascot.files
                delegate: Image {
                    anchors.fill: parent
                    source: mascot.asked.indexOf(modelData) >= 0 ? modelData : ""
                    asynchronous: true
                    fillMode: Image.PreserveAspectFit
                    // decode at display size: a 4000 px source must not sit
                    // in GPU memory at full resolution (and SVGs rasterise
                    // crisply)
                    sourceSize.width: Math.ceil(mascot.width)
                    sourceSize.height: Math.ceil(mascot.height)
                    opacity: mascot.stillUp && mascot.want === modelData ? 1 : 0
                    visible: opacity > 0.01
                    Behavior on opacity {
                        enabled: mascot.visible
                        NumberAnimation { duration: 160 }
                    }
                    onStatusChanged: mascot.noteStill(modelData,
                        status === Image.Ready, status === Image.Error)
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
                Behavior on opacity {   // (the faces are not on screen at
                    // all while artwork is)
                    enabled: mascot.visible && !mascot.showArt
                    NumberAnimation { duration: 160 }
                }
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
