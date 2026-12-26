import QtQuick

// Transient now-playing / phone-connected toast: a slim strip along the bottom
// edge, bottom-left, below everything else on the street and detail layouts
// (the street centre column and the detail shift LEDs run to y≈670, the
// detail dial's band to y≈676 for x<340). The envelope (fade in / hold /
// fade out) and the two lines are computed Python-side by
// decisions.MediaToast; this only renders sensors.toast_*. Hidden on the map
// layout (it has its own persistent NowPlaying), on the turbo/cockpit
// layouts (their alert-banner slot shows the track instead — there is no
// free strip along their bottom edge) and in ACC mode (the media screen
// already shows the same track fullscreen).
Rectangle {
    id: toast
    readonly property bool hasL2: sensors.toast_line2 !== ""
    // natural text widths via TextMetrics (implicitWidth of an eliding Text
    // depends on its width -> binding loop)
    TextMetrics { id: m1; font: l1.font; text: sensors.toast_line1 }
    TextMetrics { id: m2; font: l2.font; text: sensors.toast_line2 }
    readonly property real w1: Math.min(360, Math.ceil(m1.advanceWidth))
    readonly property real w2: hasL2 ? Math.min(260, Math.ceil(m2.advanceWidth)) + 26 : 0
    width: 12 + 32 + 12 + w1 + w2 + 16
    height: 40
    radius: 10
    x: sensors.layout_name === "detail" ? 352 : 24   // detail: clear of the dial's band
    anchors.bottom: parent.bottom
    anchors.bottomMargin: 4
    color: Qt.rgba(0.016, 0.024, 0.04, 0.94)
    border.width: 1
    border.color: Theme.hairline
    readonly property bool ownSlot: sensors.layout_name === "map"
        || sensors.layout_name === "turbo" || sensors.layout_name === "cockpit"
    opacity: sensors.toast_alpha * (ownSlot || sensors.acc_mode ? 0 : 1)
    visible: opacity > 0.01

    Rectangle {   // album art (real cover when fetched, placeholder disc else)
        x: 12
        anchors.verticalCenter: parent.verticalCenter
        width: 32
        height: 32
        radius: 6
        color: Qt.rgba(1, 1, 1, 0.05)
        border.width: 1
        border.color: Theme.hairline
        Image {
            id: toastCover
            anchors.fill: parent
            anchors.margins: 1
            source: sensors.track_art_path
                    ? "file://" + sensors.track_art_path : ""
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
            // fade IN only: the toast announces the new track, so the old
            // cover must vanish instantly (snap down), never linger fading
            // out under the new title. The map's NowPlaying keeps the
            // symmetric cross-fade — it's a persistent element.
            opacity: status === Image.Ready ? 1 : 0
            visible: opacity > 0.01
            Behavior on opacity {
                enabled: toastCover.opacity < 0.99   // animate upward only
                NumberAnimation { duration: 350 }
            }
        }
        Text {
            anchors.centerIn: parent
            opacity: 1 - toastCover.opacity
            visible: opacity > 0.01
            text: String.fromCodePoint(sensors.media_art_icon)
            font.family: Theme.fontIcons
            font.pixelSize: 20
            color: Theme.labelDim
        }
    }
    Text {
        id: l1
        x: 56
        anchors.verticalCenter: parent.verticalCenter
        width: toast.w1
        elide: Text.ElideRight
        text: sensors.toast_line1
        font.family: Theme.fontMain
        font.bold: true
        font.pixelSize: 21
        color: Theme.value
    }
    Text {   // separator dot
        x: 56 + toast.w1 + 8
        anchors.verticalCenter: parent.verticalCenter
        visible: toast.hasL2
        text: "·"
        font.family: Theme.fontMono
        font.pixelSize: 17
        color: Theme.labelDim
    }
    Text {
        id: l2
        x: 56 + toast.w1 + 26
        anchors.verticalCenter: parent.verticalCenter
        width: toast.w2 - 26
        elide: Text.ElideRight
        text: sensors.toast_line2
        font.family: Theme.fontMono
        font.pixelSize: 16
        color: Theme.labelAccent
    }
}
