import QtQuick
import QtQuick.Controls.Basic
import Mtee

// "Rename group" (plan 148, P5): the name field starts with the group's name; ``ref`` is the group
// identifier, which changes each time the dialog opens, so the field is filled again then. Rename
// refuses an empty or a duplicate name with the store's sentence. The core sets workspace, backend,
// ref and dialog after loading.
Column {
    id: form

    property var workspace
    property var backend
    property string ref: ""
    property var dialog
    property string problem: ""

    objectName: "transitionsRenameDialog"
    width: 440
    spacing: 14

    function prefill() {
        if (!form.backend || form.ref.length === 0) return
        name.text = form.backend.groupName(form.ref)
        form.problem = ""
        name.selectAll()
    }

    function rename() {
        if (!form.backend) return
        const error = form.backend.renameGroup(form.ref, name.text)
        if (error.length > 0) {
            form.problem = error
            return
        }
        form.dialog.close()
    }

    onRefChanged: prefill()
    onBackendChanged: prefill()
    Component.onCompleted: {
        prefill()
        name.forceActiveFocus()
    }

    Text {
        width: parent.width
        text: "Rename group"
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
        onAccepted: form.rename()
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
            objectName: "transitionsGroupRename"
            text: "Rename"
            kind: "primary"
            onClicked: form.rename()
        }

        TextButton {
            objectName: "transitionsGroupCancel"
            text: "Cancel"
            kind: "ghost"
            onClicked: form.dialog.close()
        }
    }
}
