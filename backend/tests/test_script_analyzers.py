from textwrap import dedent

from app.analysis.models import FileAnalysis
from app.analysis.parser import parse_source


def js(code: str, path: str = "m.js", language: str = "JavaScript") -> FileAnalysis:
    return parse_source(path, language, dedent(code))


def ts(code: str, path: str = "m.ts") -> FileAnalysis:
    return js(code, path, "TypeScript")


def test_imports_requires_and_exports() -> None:
    result = js(
        """\
        import React, { useState as useS } from "react";
        import * as path from "path";
        const { Pool } = require("pg");
        export * from "./other";
        export const a = 1;
        export default function main() {}
        module.exports.helper = helper;
        const lazy = () => import("./page");
        """
    )

    assert [i.module for i in result.imports] == ["react", "path", "pg", "./other", "./page"]
    assert result.imports[0].names[1].alias == "useS"
    assert [e.name for e in result.exports] == ["*", "a", "default", "helper"]


def test_symbols_and_callers() -> None:
    result = js(
        """\
        class Repo extends Base {
          find = (id) => query(id);
          save() { return new Thing(); }
        }
        const run = async () => { await new Repo().save(); };
        const api = { list() { go(); }, one: function () {} };
        """
    )

    assert [s.qualified_name for s in result.symbols] == [
        "Repo", "Repo.find", "Repo.save", "run", "list", "one"
    ]
    assert result.symbols[0].bases == ["Base"]
    assert ("query", "Repo.find") in {(c.callee, c.caller) for c in result.calls}
    assert ("Thing", "new") in {(c.callee, c.kind) for c in result.calls}


def test_typescript_types_and_heritage() -> None:
    result = ts(
        """\
        interface Named extends Base {}
        type Id = string;
        enum Color { Red }
        abstract class User<T> extends Model<T> implements Named, Other<T> {}
        """
    )

    assert [s.kind for s in result.symbols] == ["interface", "type", "enum", "class"]
    assert result.symbols[3].bases == ["Model"]
    assert result.symbols[3].implements == ["Named", "Other"]


def test_react_events_and_renders() -> None:
    result = ts(
        """\
        export function Form() {
          const save = useCallback(() => post(), []);
          return (<Panel>
            <button onClick={save}>a</button>
            <button onClick={() => remove(1)}>b</button>
            <form onSubmit={handleSubmit(save)} />
          </Panel>);
        }
        """,
        "Form.tsx",
    )

    assert [(e.event, e.handlers) for e in result.ui_events] == [
        ("onClick", ["save"]), ("onClick", ["remove"]),
        ("onSubmit", ["handleSubmit", "save"]),
    ]
    assert [c.callee for c in result.calls if c.kind == "render"] == ["Panel"]
    assert "Form.save" in [s.qualified_name for s in result.symbols]


def test_express_routes_and_mounts() -> None:
    result = js(
        """\
        const express = require("express");
        const app = express();
        const router = express.Router();
        app.use("/api", router);
        app.get("env");
        router.post("/login", auth, controller.login);
        router.route("/items").get(list).delete(remove);
        """
    )

    assert {(r.method, r.path, r.handler) for r in result.routes} == {
        ("POST", "/login", "controller.login"),
        ("GET", "/items", "list"), ("DELETE", "/items", "remove"),
    }
    assert result.router_mounts[0].child == "router"
    assert result.requests == []


def test_nestjs_routes() -> None:
    result = ts(
        """\
        import { Controller, Get, Post } from "@nestjs/common";
        @Controller("users")
        export class UsersController {
          @Get(":id")
          one() {}
          @Post()
          create() {}
        }
        """
    )

    assert [(r.method, r.path, r.handler) for r in result.routes] == [
        ("GET", "/users/:id", "UsersController.one"),
        ("POST", "/users", "UsersController.create"),
    ]


def test_http_requests() -> None:
    result = ts(
        """\
        import axios from "axios";
        const http = axios.create({ baseURL: "/api/v1" });
        fetch(`/users/${id}`);
        fetch("/a", { method: "put" });
        fetch("/b", options);
        axios.post("/login", body);
        axios({ url: "/c", method: "patch" });
        http.get("/items?key=secret");
        apiClient.delete("/d");
        """
    )

    assert [(r.method, r.url, r.confidence) for r in result.requests] == [
        ("GET", "/users/{id}", "high"), ("PUT", "/a", "high"),
        ("UNKNOWN", "/b", "high"), ("POST", "/login", "high"),
        ("PATCH", "/c", "high"), ("GET", "/api/v1/items?…", "high"),
        ("DELETE", "/d", "low"),
    ]


def test_lookalikes_are_not_reported() -> None:
    result = js(
        """\
        function fetch(x) {}
        fetch("/not-http");
        cache.get("/key");
        map.get("a");
        db.connect();
        model.fit(data);
        """
    )

    assert result.routes == result.requests == result.signals == []


def test_database_signals() -> None:
    result = ts(
        """\
        import { PrismaClient } from "@prisma/client";
        import mongoose from "mongoose";
        const prisma = new PrismaClient();
        mongoose.connect("mongodb://root:pw@host/db");
        """
    )

    assert [s.target for s in result.signals] == [
        "@prisma/client.PrismaClient", "mongoose.connect"
    ]
    assert "root:pw" not in result.model_dump_json()


def test_malformed_source_is_partial() -> None:
    result = js("function ok() {}\nfunction (( {{{\n")

    assert result.status == "partial"
    assert result.errors
    assert "ok" in [s.name for s in result.symbols]


def test_deep_nesting_does_not_recurse() -> None:
    result = js("x = " + "[" * 20000 + "]" * 20000 + ";\n")

    assert not any("Analyzer error" in e for e in result.errors)
