import QtQuick
import Mtee

// "Remove from tracklist" (plan 148, P6): the confirmation before a cue rewrite. ``ref`` is the
// JSON the action opened the dialog with: track_id, ref (the cue track number), title and cue (the
// file name). The core sets workspace, backend, ref and dialog after loading; every binding reads
// ``ref`` again, since it changes each time the dialog opens.
Column {
    id: confirm

    property var workspace
    property var backend
    property string ref: ""
    property var dialog

    readonly property var entry: parseEntry(ref)

    function parseEntry(text) {
        try {
            return JSON.parse(text)
        } catch (error) {
            return {}
        }
    }

    objectName: "rekordboxRemoveDialog"
    width: 440
    spacing: 14

    Text {
        width: parent.width
        text: "Remove from tracklist"
        color: Theme.textPrimary
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeTitle
        font.weight: Font.DemiBold
    }

    Text {
        objectName: "rekordboxRemoveText"
        width: parent.width
        wrapMode: Text.WordWrap
        text: "Remove \"" + (confirm.entry.title || "") + "\" from the tracklist? MTEE rewrites "
            + (confirm.entry.cue || "the cue sheet") + "; the previous version goes to the Recycle Bin."
        color: Theme.textSecondary
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSecondary
    }

    Row {
        spacing: 8

        DangerButton {
            objectName: "rekordboxRemoveConfirm"
            text: "Remove"
            onClicked: {
                confirm.backend.confirm(confirm.ref)
                confirm.dialog.close()
            }
        }

        TextButton {
            objectName: "rekordboxRemoveCancel"
            text: "Cancel"
            kind: "ghost"
            onClicked: confirm.dialog.close()
        }
    }
}
