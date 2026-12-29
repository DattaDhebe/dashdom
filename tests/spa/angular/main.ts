import { Component, HostListener, signal } from "@angular/core";
import { bootstrapApplication } from "@angular/platform-browser";

@Component({
  selector: "train-app",
  standalone: true,
  template: `
    @if (timetable()) {
      <h1>Departures for {{ selected() }}</h1>
      <p>{{ timetable() }}</p>
    } @else {
      <h1>{{ selected() ? "Train " + selected() : "Choose a train" }}</h1>
      <button (click)="visit('/?train=G24')">Take G24</button>
      @if (selected()) {
        <button (click)="visit('/timetable?train=G24')">View timetable</button>
      }
    }
  `,
})
class Departures {
  selected = signal("");
  timetable = signal("");

  visit(url: string) {
    history.pushState({}, "", url);
    this.restore();
  }

  @HostListener("window:popstate")
  async restore() {
    const route = new URL(location.href);
    this.selected.set(route.searchParams.get("train") ?? "");
    this.timetable.set("");
    if (route.pathname === "/timetable") {
      const { departure } = await import("./timetable");
      if (location.href === route.href) this.timetable.set(departure);
    }
  }
}

bootstrapApplication(Departures);
