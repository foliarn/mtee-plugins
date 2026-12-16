# Rekordbox

This plugin works with the recordings you make in Rekordbox. It shows the tracklist of a
recording inside MTEE, and it exports your MTEE playlists to a `rekordbox.xml` file that Rekordbox
can import.

## What it does

- **Tracklists.** When a track in your library is a Rekordbox recording with a tracklist, its row
  shows a chevron. Click the chevron to unfold the tracklist under the row.
- **Jump to a track.** Click an entry of the tracklist to play the recording from that point.
  The entry that is playing is highlighted, and the highlight follows playback.
- **Fullscreen player.** On the second page of the fullscreen player, a recording shows a
  Tracklist card. Other tracks keep their Artist card.
- **Linked tracks.** When an entry of the tracklist is also a track in your library, right-click
  it to get the usual menu of that track.
- **Export playlists.** Right-click a playlist and choose Export playlist to, then Rekordbox. A
  save dialog asks where to write the file, named after the playlist.
- **Saved transitions.** Press Ctrl+T while a recording with a tracklist plays to save the moment
  with the two entries around it. The Transitions pane keeps them in groups; see below.

## How recordings are matched

A recording is matched to its tracklist by its `.cue` file. The `.cue` file must be in the same
folder as the audio file. The cue file is matched in one of two ways:

- its name is the same as the audio file's name, or
- the name in the `FILE` line of the cue is the same as the audio file's name.

Either name can be prefixed with `<performer> - `, where the performer is the `PERFORMER` of the
cue. For example, a cue with `PERFORMER "foliarn"` and `FILE "01 FUN IMPRO.wav"` matches
`foliarn - 01 FUN IMPRO.wav`.

Nothing looser is matched. A recording that you have renamed completely is not matched. To match
it again, rename its `.cue` file so that it has the same name as the audio file.

## Importing into Rekordbox

1. In MTEE, right-click a playlist and choose Export playlist to, then Rekordbox.
2. The save dialog opens every time. The file is named after the playlist, for example
   `Warm-up.xml`; choose the folder you will keep. The dialog opens in the folder of your last
   export.
3. In Rekordbox, open Preferences, then Advanced, then Database. Next to rekordbox xml, choose
   that file.
4. If the rekordbox xml tree is hidden in the browser view, enable it there.
5. Your playlists are under rekordbox xml, in the folder MTEE.
6. Drag the playlists into the collection or into your own playlists in Rekordbox.

Exporting a playlist into a file that MTEE wrote before adds the playlist to it, and exporting the
same playlist again replaces its earlier copy, so choose the same file to keep several playlists in
one file. The
previous `rekordbox.xml` is sent to the Recycle Bin, so you can restore it from there. A
`rekordbox.xml` that was not made by MTEE is never changed: export to another file instead.

## Saved transitions

- **Save.** Press Ctrl+T while a recording plays to save the moment, with the entries of its
  tracklist before and after it. Ctrl+T saves only in a recording with a tracklist (a `.cue`
  file); in any other track it saves nothing and says so.
- **Groups.** The Transitions pane lists the Saved transitions group and your own groups. Drag a
  transition from its group page onto a group in the pane to add it there. A transition in
  Saved transitions stays there when you add it to a group.
- **Menu.** Right-click a transition, or click its "…" button, for Play, Add to group, Add note
  or Edit note, Go to mix (shows the recording in the library), Remove from this group (Delete in
  Saved transitions, which asks first), and Move up or Move down.
- **Jump.** A click on a transition plays its recording a few seconds before the moment. The
  Settings page of the plugin sets how many seconds; the default is 10.

## Data

The plugin reads `.cue` files and only reads them. It never changes your audio files or your cue
files. It does not use the network.

## Settings

The Settings page of the plugin sets how many seconds before a saved transition a jump starts
(10 by default, 0 to 120). The export file is chosen in the save dialog of each export.

Licence: GPL-3.0-or-later.
