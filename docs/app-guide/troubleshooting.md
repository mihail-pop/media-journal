# Troubleshooting

---

### YouTube "Video unavailable" Error

**The Problem:**  
When playing trailers or music within the app, you might encounter a black screen with the message: *"Video unavailable, watch on YouTube."*

**The Cause:**  
YouTube can block embedded playback for many popular videos when Media Journal is accessed through a numeric IP address, like `http://192.168.1.15:8090` or `http://127.0.0.1:8090`. If many or most videos aren't playing, this is the first thing to check.

**The Solutions:**  
Use a named address instead of the numeric IP. Here are some options depending on your setup:

1. **Host Machine (Localhost):**  
   If you are on the computer running the app, open `http://localhost:8090`. Use your configured port if it differs.

2. **Tailscale (Private Remote Access):**  
   If you use Tailscale to access the app across your devices, you can use your Tailscale machine name or MagicDNS URL instead of the IP address. *(See [Remote Access](../configuration/remote-access.md))*

3. **Cloudflare Tunnels (Public Remote Access):**  
   A configured domain such as `https://your-domain.com` gives you a named HTTPS address for accessing the app. *(See [Remote Access](../configuration/remote-access.md))*

4. **Local DNS:**  
   If you only want to fix this on your home network without exposing the app, you can set up a local DNS (either in your router settings or by running an app like Pi-hole). This allows you to assign a custom local name like `http://mediajournal.local:8090`.

> **Note:** An individual video can also fail because it was deleted, made private or does not allow embedded playback.
