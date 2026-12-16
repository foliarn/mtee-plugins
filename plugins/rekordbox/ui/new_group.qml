import QtQuick
import QtQuick.Controls.Basic
import Mtee

// "New group" (plan 148, P4): the name of a new transitions group. Create refuses an empty or a
// duplicate name with the store's sentence, shown under the field; nothing changes then. The core
// sets workspace, backend, ref and dialog after loading.
Column {
    id: form

    property var workspace
    property var backend
    property string ref: ""
    property var dialog
    property string problem: ""

    objectName: "transitionsNewGroupDialog"
    width: 440
    spacing: 14

    function create() {
        if (!form.backend) return
        const error = form.backend.createGroup(name.text)
        if (error.length > 0) {
            form.problem = error
            return
        }
        form.dialog.close()
    }

    Component.onCompleted: name.forceActiveFocus()

    Text {
        width: parent.width
        text: "New group"
        color: Theme.textPrimary
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeTitle
        font.weight: Font.DemiBold
    }

    TextField {
        id: name
        objectName: "transitionsGroupName"
        width: parent.width
        height: 40
        placeholderText: "Name"
        color: Theme.textPrimary
        placeholderTextColor: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: 16
        background: Rectangle {
            radius: Theme.radius
            color: Theme.editor
            border.color: name.activeFocus ? Theme.focus : Theme.separator
        }
        onAccepted: form.create()
    }

    Text {
        objectName: "transitionsGroupProblem"
        visible: form.problem.length > 0
        width: parent.width
        wrapMode: Text.WordWrap
        text: form.problem
        color: Theme.danger
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSecondary
    }

    Row {
        spacing: 8

        TextButton {
            objectName: "transitionsGroupCreate"
            text: "Create"
            kind: "primary"
            onClicked: form.create()
        }

        TextButton {
            objectName: "transitionsGroupCancel"
            text: "Cancel"
            kind: "ghost"
            onClicked: form.dialog.close()
        }
    }
}
