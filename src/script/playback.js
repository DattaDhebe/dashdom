({HTMLElement, document, invoke, nodeId, enqueue, Event, DOMException, defineConstants}, {define}) => {
    // Audio and video expose a DOM, but playback is always denied. In
    // particular, play() must reach a page's promise rejection handler
    // without queuing a resource or pretending that playback succeeded.
    class HTMLMediaElement extends HTMLElement {
        #muted = invoke("attr", this[nodeId], "muted") !== null;
        #start = 0;
        get paused() { return true; }
        get ended() { return false; }
        get seeking() { return false; }
        get error() { return null; }
        get currentSrc() { return ""; }
        get networkState() { return 0; }
        get readyState() { return 0; }
        get duration() { return NaN; }
        get currentTime() { return this.#start; }
        set currentTime(value) {
            value = +value;
            if (!Number.isFinite(value)) throw new TypeError("Expected a finite time");
            this.#start = value;
        }
        get muted() { return this.#muted; }
        set muted(value) {
            const changed = this.muted !== !!value;
            this.#muted = !!value;
            if (changed) enqueue({delay:0}, () => this.dispatchEvent(new Event("volumechange")));
        }
        get preload() {
            const hint = this.getAttribute("preload")?.toLowerCase();
            if (hint === "" || hint === "auto") return "auto";
            return hint === "none" ? "none" : "metadata";
        }
        set preload(value) { this.setAttribute("preload", value); }
        canPlayType(type) {
            if (!arguments.length) throw new TypeError("Expected a media type");
            String(type);
            return "";
        }
        play() {
            return Promise.reject(new DOMException("Media playback is disabled.", "NotAllowedError"));
        }
        pause() {}
        load() {}
    }
    defineConstants(HTMLMediaElement, {
        NETWORK_EMPTY:0, NETWORK_IDLE:1, NETWORK_LOADING:2, NETWORK_NO_SOURCE:3,
        HAVE_NOTHING:0, HAVE_METADATA:1, HAVE_CURRENT_DATA:2, HAVE_FUTURE_DATA:3, HAVE_ENOUGH_DATA:4
    });
    class HTMLAudioElement extends HTMLMediaElement {}
    class HTMLVideoElement extends HTMLMediaElement {
        get videoWidth() { return 0; }
        get videoHeight() { return 0; }
    }
    function reflect(key, name) {
        const type = key === "playsInline" ? HTMLVideoElement : HTMLMediaElement;
        define(type.prototype, key, {__proto__:null,
            configurable:true, enumerable:true,
            get() { return this.hasAttribute(name); },
            set(value) { if (value) this.setAttribute(name, ""); else this.removeAttribute(name); }
        });
    }
    reflect("controls", "controls");
    reflect("autoplay", "autoplay");
    reflect("loop", "loop");
    reflect("defaultMuted", "muted");
    reflect("playsInline", "playsinline");
    function Audio(src) {
        if (!new.target) throw new TypeError("Audio requires new");
        const audio = document.createElement("audio");
        audio.preload = "auto";
        if (src !== undefined) audio.src = src;
        return audio;
    }
    Audio.prototype = HTMLAudioElement.prototype;
    return {HTMLMediaElement, HTMLAudioElement, HTMLVideoElement, Audio};
}
