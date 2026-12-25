- `probe-group live-queue --variant NAME=FOLDER` (two or more) plays one planned group once per build of a mod and prints how the runs
  differ (88.4). Each build gets its own rig folder and a probe config made from its own files; the rig is put back afterwards. Such a run is
  never recorded, accepted or archived.
