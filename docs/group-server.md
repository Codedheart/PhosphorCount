# Running your own group server

**You don't need this to use Phosphor Count.** The download already has a server built in, so hosting,
joining and share codes just work. This is only for people building their own version of the app from
the source code who want it to use their own server.

Group sessions and share codes run on a free Firebase Realtime Database. You set it up once, and nobody
who uses your build has to do anything.

1. Go to [console.firebase.google.com](https://console.firebase.google.com), sign in with a Google
   account and **Create a project** (any name, e.g. `phosphor-count`). Analytics isn't needed.
2. In the project, open **Build > Realtime Database > Create Database**. Pick a location near your
   group and choose **Start in locked mode**.
3. Open the **Rules** tab, replace everything with the contents of
   [`firebase-rules.json`](../firebase-rules.json), and click **Publish**.
4. Copy the database URL from the **Data** tab, e.g.
   `https://phosphor-count-default-rtdb.firebaseio.com`, and put it in `DEFAULT_SERVER` in
   `phosphor/sync.py`. Builds made after that have group sessions built in.
   To try it before rebuilding, set `"group_server"` to that URL in your `config.json`.

The free plan allows 100 people connected at once and far more data than timers will ever use.
