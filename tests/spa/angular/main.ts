import { Component, signal } from "@angular/core";
import { bootstrapApplication } from "@angular/platform-browser";

@Component({
  selector: "train-app",
  standalone: true,
  template: `
    <h1>{{ selected() ? "Train G24" : "Choose a train" }}</h1>
    <button (click)="choose()">Take G24</button>
  `,
})
class Departures {
  selected = signal(false);
  choose() {
    history.pushState({}, "", "/?train=G24");
    this.selected.set(true);
  }
}

bootstrapApplication(Departures);
