import QtQuick

// One tag on the map: a street name, a route number, a place name, a named
// place with an icon (fuel station, hospital) or a bare icon marker
// (workshop, food, market, pharmacy, car park). MapItem (map_item.py) owns a pool of these — it sets text / kind /
// shown a few times a second and moves x / y / scale every frame, so nothing
// here is bound to the sensors. (x, y) is the point of the ground the tag is
// pinned to; the tag is centred on it.
Item {
    id: tag
    objectName: "mapLabel"
    property string text: ""
    // road | ref | city | town | hood | fuel | hosp
    // | repair | food | market | pharm | park
    property string kind: "road"
    property bool shown: false
    readonly property bool isPlace: kind === "city" || kind === "town"
                                    || kind === "hood"
    readonly property var poi: ({
        "fuel":   ["\u{F0298}", Qt.rgba(1.00, 0.69, 0.18, 1)],   // gas-station
        "hosp":   ["\u{F02E0}", Qt.rgba(1.00, 0.36, 0.45, 1)],   // hospital-box
        "repair": ["\u{F05B7}", Qt.rgba(0.62, 0.80, 1.00, 1)],   // wrench
        "food":   ["\u{F0A70}", Qt.rgba(1.00, 0.52, 0.30, 1)],   // fork-knife
        "market": ["\u{F0110}", Qt.rgba(0.36, 0.86, 0.56, 1)],   // cart
        "pharm":  ["\u{F0402}", Qt.rgba(0.93, 0.45, 0.95, 1)],   // pill
        "park":   ["\u{F03E3}", Qt.rgba(0.45, 0.62, 1.00, 1)]    // parking
    })[kind]
    readonly property bool isIcon: poi !== undefined && text === ""
    width: 0; height: 0
    opacity: shown ? 1 : 0
    visible: opacity > 0.01
    Behavior on opacity {
        enabled: tag.parent ? tag.parent.visible : false
        NumberAnimation { duration: 280 }
    }

    // street names, route numbers, fuel: a chip
    Rectangle {
        visible: !tag.isPlace && !tag.isIcon
        anchors.centerIn: parent
        width: row.width + 22
        height: 30
        radius: 6
        color: tag.kind === "ref" ? Theme.d(Qt.rgba(0.353, 0.651, 0.918, 1.0))
                                  : Qt.rgba(0.01, 0.03, 0.06, 0.82)
        border.width: 1
        border.color: tag.poi ? Theme.d(Qt.rgba(tag.poi[1].r, tag.poi[1].g, tag.poi[1].b, 0.75))
                                          : Theme.d(Qt.rgba(0.353, 0.651, 0.918, 0.55))
        Row {
            id: row
            anchors.centerIn: parent
            spacing: 6
            Text {
                visible: tag.poi !== undefined
                anchors.verticalCenter: parent.verticalCenter
                text: tag.poi ? tag.poi[0] : ""
                font.family: Theme.fontIcons
                font.pixelSize: 20
                color: tag.poi ? Theme.d(tag.poi[1]) : "transparent"
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: tag.text.toUpperCase()
                font.family: Theme.fontCondensed
                font.weight: Font.DemiBold
                font.pixelSize: 22
                font.letterSpacing: 0.8
                color: tag.kind === "ref" ? "#04121f"
                                          : Theme.d(Qt.rgba(0.87, 0.92, 0.98, 1.0))
            }
        }
    }

    // a marker: a round badge with the icon, no name
    Rectangle {
        visible: tag.isIcon
        anchors.centerIn: parent
        width: 32; height: 32; radius: 16
        color: Qt.rgba(0.01, 0.03, 0.06, 0.82)
        border.width: 1
        border.color: tag.poi ? Theme.d(Qt.rgba(tag.poi[1].r, tag.poi[1].g, tag.poi[1].b, 0.7))
                              : "transparent"
        Text {
            anchors.centerIn: parent
            text: tag.poi ? tag.poi[0] : ""
            font.family: Theme.fontIcons
            font.pixelSize: 19
            color: tag.poi ? Theme.d(tag.poi[1]) : "transparent"
        }
    }

    // towns and neighbourhoods: bare wide-spaced capitals, like a map sheet
    Text {
        visible: tag.isPlace
        anchors.centerIn: parent
        text: tag.text.toUpperCase()
        font.family: Theme.fontCondensed
        font.weight: Font.DemiBold
        font.pixelSize: tag.kind === "city" ? 34 : tag.kind === "town" ? 28 : 21
        font.letterSpacing: tag.kind === "hood" ? 4 : 7
        color: Theme.d(Qt.rgba(0.353, 0.651, 0.918,
                               tag.kind === "hood" ? 0.62 : 0.9))
        style: Text.Outline
        styleColor: Qt.rgba(0, 0, 0, 0.85)
    }
}
