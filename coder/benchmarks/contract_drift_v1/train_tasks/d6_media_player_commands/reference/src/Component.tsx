import { useEffect, useReducer } from "react";
import { describeCommand } from "./helpers";
import { reducer } from "./reducer";
import { initialState } from "./types";
import type { Command } from "./types";

function groupOf(c: Command): "transport" | "settings" {
  switch (c.type) {
    case "play":
    case "pause":
    case "seek":
      return "transport";
    case "setVolume":
    case "setSpeed":
      return "settings";
    default: {
      const unhandled: never = c;
      return unhandled;
    }
  }
}

export function PlayerPanel() {
  const [state, dispatch] = useReducer(reducer, initialState);

  useEffect(() => {
    let active = true;
    fetch("http://localhost/api/commands")
      .then((res) => res.json())
      .then((commands: Command[]) => {
        if (active) dispatch({ type: "loaded", commands });
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <section>
      <p>{`Track: ${state.trackId ?? "none"}`}</p>
      <p>{`Status: ${state.playing ? "playing" : "paused"}`}</p>
      <p>{`Position: ${state.positionSec}s`}</p>
      <p>{`Volume: ${state.volume}%`}</p>
      <p>{`Speed: ${state.speed}x`}</p>
      <ul>
        {state.history.map((c, i) => (
          <li key={i}>{`${groupOf(c)}: ${describeCommand(c)}`}</li>
        ))}
      </ul>
    </section>
  );
}
