import { HttpClient, provideHttpClient, withFetch } from "@angular/common/http";
import { Component, inject, signal } from "@angular/core";
import { bootstrapApplication } from "@angular/platform-browser";

const backend = document.body.getAttribute("data-backend");

@Component({
  selector: "train-app",
  standalone: true,
  template: `
    @if (departure()) {
      <h1>Departures for G24</h1>
      <p>{{ departure() }}</p>
    } @else if (selected()) {
      <h1>Train G24</h1>
      <button (click)="view()">View timetable</button>
    } @else {
      <h1>Choose a train</h1>
      <button (click)="select()">Take G24</button>
    }
  `,
})
class Departures {
  readonly http = inject(HttpClient);
  readonly selected = signal(false);
  readonly departure = signal("");

  select() {
    history.pushState({}, "", "/?train=G24");
    this.selected.set(true);
  }

  async view() {
    history.pushState({}, "", "/timetable?train=G24");
    try {
      const { lookup } = await import("./timetable");
      this.departure.set(await lookup(this.http, backend === "plain"));
    } catch {
      this.departure.set("Load failed");
    }
  }
}

bootstrapApplication(Departures, {
  providers: [backend === "fetch" ? provideHttpClient(withFetch()) : provideHttpClient()],
});
