import QtQuick
import QtQuick.Shapes

// The mascot layout's character slot. It shows the OWNER'S OWN artwork: one
// image file per mood dropped into mascot/ (neutral.* / happy.* / optional
// alert.* — see mascot/README.md), resolved once at startup by
// cluster_qml.mascot_art into sensors.mascot_art. Which mood is up is decided
// Python-side (decisions.MascotMood -> sensors.mascot_mood): "neutral" off
// boost, "happy" on boost, "alert" while a blinking tell-tale is active.
// This item only renders: a cross-fade between the mood images, a small pop
// when the mood turns happy, and a red pulse ring on alert. With no artwork
// installed a plain icon-font face stands in so the slot is never empty.
Item {
    id: mascot
    width: 480
    height: 480

    readonly property string mood: sensors.mascot_mood
    readonly property var art: sensors.mascot_art
    readonly property bool hasArt: art.neutral !== "" || art.happy !== ""
                                   || art.alert !== ""
    // a file that fails to decode (truncated copy, unsupported format) must
    // not leave an empty hole: fall back to the placeholder face
    property bool broken: false
    readonly property bool showArt: hasArt && !broken
    property bool alertRing: true      // red pulse ring around the slot on alert
    property bool showHint: true       // "add your art" caption on the placeholder

    // best available image for a mood: its own file, else the nearest stand-in
    // (no alert art -> the neutral image plus the red ring)
    function artFor(m) {
        if (m === "happy")
            return art.happy || art.neutral || art.alert
        if (m === "alert")
            return art.alert || art.neutral || art.happy
        return art.neutral || art.happy || art.alert
    }
    readonly property string want: showArt ? artFor(mood) : ""
    // distinct files only: moods sharing one image switch without a flicker
    readonly property var files: {
        const out = []
        for (const m of ["neutral", "happy", "alert"])
            if (art[m] !== "" && out.indexOf(art[m]) < 0)
                out.push(art[m])
        return out
    }

    // the "just hit boost" pop — a plain scale bump on whatever is shown
    onMoodChanged: if (mood === "happy" && visible) pop.restart()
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

        // ---- owner artwork: one Image per file, all loaded up front (the
        // model is constant, so the delegates are built exactly once) ----
        Item {
            anchors.fill: parent
            visible: mascot.showArt
            // artwork is informational: it dims with the night palette (it
            // sits on black, so opacity == the luminance scale Theme.d()
            // applies to every other informational colour)
            opacity: 1 - Theme.dim * 0.55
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
                                         mascot.broken = true
                }
            }
        }

        // ---- placeholder (no artwork installed): icon-font faces, in Theme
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
                text: "YOUR ART HERE\nmascot/neutral.png + happy.png"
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
