#!/usr/bin/env bash
# Initialises replica set rs0 once, creates the root user through the localhost
# exception, then applies db/mongo/init.js (collections, validators, roles, users).
set -e
until mongosh --quiet --port 27031 --eval "db.adminCommand('ping').ok" >/dev/null 2>&1; do sleep 1; done

mongosh --quiet --port 27031 --eval '
try { rs.status(); print("replica set already initiated"); }
catch (e) {
  if (e.codeName === "NotYetInitialized") {
    rs.initiate({_id: "rs0", members: [
      {_id: 0, host: "127.0.0.1:27031", priority: 2},
      {_id: 1, host: "127.0.0.1:27032"},
      {_id: 2, host: "127.0.0.1:27033"}]});
    print("replica set initiated");
  } else { print("rs.status: " + e.codeName); }
}'

until mongosh --quiet --port 27031 --eval "db.hello().isWritablePrimary" 2>/dev/null | grep -q true; do sleep 1; done

mongosh --quiet --port 27031 --eval "
try { db.getSiblingDB('admin').createUser({user: '$MONGO_ROOT_USER', pwd: '$MONGO_ROOT_PASSWORD', roles: ['root']}); print('root user created'); }
catch (e) { print('root user: ' + e.codeName); }"

mongosh --quiet "mongodb://$MONGO_ROOT_USER:$MONGO_ROOT_PASSWORD@127.0.0.1:27031/admin?replicaSet=rs0" /init.js
echo "mongo-init done"
