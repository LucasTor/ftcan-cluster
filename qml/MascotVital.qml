import QtQuick

// One cell of the mascot layout's vitals grid: a mono caption (name + dim
// unit) over a bold value. The layout formats the value string and decides
// `warn`, each from its own sensor, so a cell costs one binding per sensor;
// `active: false` is the blank state ("—", no warn colour) used during the
// boot intro, a CAN dropout, or when the reading itself is absent (cold EGT).
Item {
    id: cell
    property string label: ""
    property string unit: ""
    property string value: ""
    property bool active: true
    property bool warn: false
    property color warnColor: Theme.ttRed

    width: 184
    height: 96

    // caption: NAME + unit, centred as one line on a shared baseline
    Item {
        anchors.horizontalCenter: parent.horizontalCenter
        width: nameText.width + (unitText.text !== "" ? 8 + unitText.width : 0)
        height: 1
        Text {
            id: nameText
            anchors.baseline: parent.top
            anchors.baselineOffset: 17
            text: cell.label
            font.family: Theme.fontMono
            font.pixelSize: 20
            color: Theme.labelDim
        }
        Text {
            id: unitText
            anchors.left: nameText.right
            anchors.leftMargin: 8
            anchors.baseline: nameText.baseline
            text: cell.unit
            font.family: Theme.fontMono
            font.pixelSize: 20
            color: Theme.unitDim
        }
    }

    Text {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.baseline: parent.top
        anchors.baselineOffset: 72
        text: cell.active ? cell.value : "—"
        font.family: Theme.fontBold
        font.bold: true
        font.pixelSize: 60
        color: !cell.active ? Theme.labelDim
             : cell.warn ? cell.warnColor : Theme.text
    }
}
