import QtQuick
import Mtee

// "Delete group" (plan 148, P5): the confirmation of a deletion. The transitions stay in Saved
// transitions and in their other groups; only the group and its links go. ``ref`` is the group
// identifier. The fixed group cannot be deleted (the tab action is then disabled). The core sets
// workspace, backend, ref and dialog after loading.
Column {
    id: confirm

    property var workspace
    property var backend
    property string ref: ""
    property var dialog
    property string problem: ""

    objectName: "transitionsDeleteDialog"
    width: 440
    spacing: 14

    function groupName() {
        return confirm.backend && confirm.ref.length > 0 ? confirm.backend.groupName(confirm.ref) : ""
    }

    function remove() {
        if (!confirm.backend) return
        const error = confirm.backend.deleteGroup(confirm.ref)
        if (error.length > 0) {
            confirm.problem = error
            return
        }
        confirm.dialog.close()
    }

    onRefChanged: problem = ""

    Text {
        width: parent.width
        text: "Delete group?"
        color: Theme.textPrimary
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeTitle
        font.weight: Font.DemiBold
    }

    Text {
        objectName: "transitionsDeleteText"
        width: parent.width
        wrapMode: Text.WordWrap
        text: "Delete \"" + confirm.groupName() + "\"? Its transitions stay in Saved transitions and "
            + "in their other groups."
        color: Theme.textSecondary
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSecondary
    }

    Text {
        objectName: "transitionsDeleteProblem"
        visible: confirm.problem.length > 0
        width: parent.width
        wrapMode: Text.WordWrap
        text: confirm.problem
        color: Theme.danger
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSecondary
    }

    Row {
        spacing: 8

        DangerButton {
            objectName: "transitionsDeleteConfirm"
            text: "Delete"
            onClicked: confirm.remove()
        }

        TextButton {
            objectName: "transitionsDeleteCancel"
            text: "Cancel"
            kind: "ghost"
            onClicked: confirm.dialog.close()
        }
    }
}
