// Runs only against the loopback replica in the disposable Compose project.
const fs = require("node:fs");
const { randomBytes } = require("node:crypto");
const admin = db.getSiblingDB("admin");
const fixture = db.getSiblingDB("fixture");
const configPath = (actor) => `/data/db/.${actor}.json`;
const password = (actor) => JSON.parse(fs.readFileSync(configPath(actor), "utf8")).password;

function createActor(database, name, roles) {
    const secret = randomBytes(32).toString("hex");
    const uri = `mongodb://${name}@127.0.0.1:27017/?replicaSet=fixture&authSource=${database.getName()}`;
    fs.writeFileSync(configPath(name), JSON.stringify({ uri, password: secret }), { mode: 0o600, flag: "wx" });
    database.createUser({ user: name, pwd: secret, roles });
}

function denied(command) {
    let result;
    try {
        result = command();
    } catch (error) {
        result = error;
    }
    assert.eq(13, result.code, "expected Unauthorized");
}

function checkFixture() {
    assert.eq(1, fixture.orders.countDocuments({}));
    assert.eq(1, fixture.entries.countDocuments({}));
    assert.eq(7, fixture.orders.findOne({ _id: "synthetic-order" }).quantity);
    assert.eq("synthetic-order", fixture.entries.findOne({ _id: "synthetic-entry" }).order);
    assert(fixture.orders.getIndexes().some((index) => index.name === "quantity_1"));
}

switch (process.env.MONGO_FIXTURE_STEP) {
    case "ready":
        assert.commandWorked(admin.runCommand({ ping: 1 }));
        break;
    case "initiate":
        assert.commandWorked(rs.initiate({ _id: "fixture", members: [{ _id: 0, host: "localhost:27017" }] }));
        break;
    case "primary": {
        const hello = admin.runCommand({ hello: 1 });
        assert.eq("fixture", hello.setName);
        assert.eq(true, hello.isWritablePrimary);
        break;
    }
    case "admin":
        // The documented localhost exception permits the first admin only.
        createActor(admin, "fixture-admin", [{ role: "root", db: "admin" }]);
        break;
    case "application":
        assert.commandWorked(admin.auth("fixture-admin", password("fixture-admin")));
        createActor(fixture, "fixture-app", [{ role: "readWrite", db: "fixture" }]);
        break;
    case "anonymous":
        denied(() => fixture.runCommand({ find: "orders" }));
        break;
    case "write": {
        assert.commandWorked(fixture.auth("fixture-app", password("fixture-app")));
        denied(() => admin.runCommand({ find: "system.users" }));
        fixture.orders.createIndex({ quantity: 1 });
        fixture.createCollection("entries");
        const session = db.getMongo().startSession();
        const data = session.getDatabase("fixture");
        try {
            session.startTransaction({ writeConcern: { w: "majority" } });
            data.orders.insertOne({ _id: "synthetic-order", quantity: 7 });
            data.entries.insertOne({ _id: "synthetic-entry", order: "synthetic-order" });
            session.commitTransaction();
            session.startTransaction();
            data.orders.insertOne({ _id: "aborted-order", quantity: 1 });
            session.abortTransaction();
        } finally {
            session.endSession();
        }
        checkFixture();
        break;
    }
    case "verify":
    case "mutate":
        assert.commandWorked(fixture.auth("fixture-app", password("fixture-app")));
        checkFixture();
        if (process.env.MONGO_FIXTURE_STEP === "mutate") {
            assert.eq(1, fixture.orders.deleteOne({ _id: "synthetic-order" }).deletedCount);
        }
        break;
    default:
        throw Error("Unknown fixture step");
}
