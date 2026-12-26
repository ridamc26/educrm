// Browser-to-browser video. The gateway only passes the first few notes that let
// the two sides find each other; picture and sound go directly between them.
export async function camera(name) {
  try {
    return { stream: await navigator.mediaDevices.getUserMedia({ video: { width: 960, height: 540 }, audio: true }), real: true };
  } catch { /* no camera, or another program such as Teams is using it */ }
  let audio = [];
  try { audio = (await navigator.mediaDevices.getUserMedia({ audio: true })).getTracks(); } catch { /* no microphone either */ }
  return { stream: new MediaStream([...card(name).captureStream(12).getTracks(), ...audio]), real: false };
}

// A quiet moving name card to send when there is no camera.
function card(name) {
  const canvas = Object.assign(document.createElement("canvas"), { width: 640, height: 360 }), c = canvas.getContext("2d");
  const first = name.split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase();
  const draw = () => {
    const t = performance.now() / 1000;
    c.fillStyle = "#1d3a9e"; c.fillRect(0, 0, 640, 360);
    c.fillStyle = "#16307f"; c.beginPath(); c.arc(320, 165, 92 + Math.sin(t * 2) * 4, 0, 7); c.fill();
    c.fillStyle = "#fff"; c.textAlign = "center"; c.textBaseline = "middle"; c.font = "650 72px Anek, sans-serif"; c.fillText(first, 320, 172);
    c.font = "500 24px Anek, sans-serif"; c.fillText(name, 320, 300);
  };
  draw();
  setInterval(draw, 90);
  return canvas;
}

export class VideoLink {
  constructor({ stream, send, onstream, onstate, starts }) {
    this.send = send;
    this.starts = starts;
    this.waiting = [];
    this.peer = new RTCPeerConnection({ iceServers: [] });
    for (const track of stream.getTracks()) this.peer.addTrack(track, stream);
    this.peer.ontrack = (e) => onstream(e.streams[0]);
    this.peer.onicecandidate = (e) => { if (e.candidate) send({ type: "ice", candidate: e.candidate.toJSON() }); };
    this.peer.onconnectionstatechange = () => onstate(this.peer.connectionState);
  }
  async take(note) {
    if (note.type === "hello" && this.starts) {
      const offer = await this.peer.createOffer({ iceRestart: Boolean(this.peer.currentLocalDescription) });
      await this.peer.setLocalDescription(offer);
      this.send({ type: "offer", sdp: offer.sdp });
    } else if (note.type === "offer") {
      await this.peer.setRemoteDescription({ type: "offer", sdp: note.sdp });
      await this.peer.setLocalDescription(await this.peer.createAnswer());
      this.send({ type: "answer", sdp: this.peer.localDescription.sdp });
      await this.flush();
    } else if (note.type === "answer") {
      if (this.peer.signalingState === "have-local-offer") await this.peer.setRemoteDescription({ type: "answer", sdp: note.sdp });
      await this.flush();
    } else if (note.type === "ice") {
      if (this.peer.remoteDescription) await this.peer.addIceCandidate(note.candidate).catch(() => {}); else this.waiting.push(note.candidate);
    }
  }
  async flush() { for (const c of this.waiting.splice(0)) await this.peer.addIceCandidate(c).catch(() => {}); }
  close() { this.peer.close(); }
}
