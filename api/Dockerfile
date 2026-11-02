FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /build
COPY pom.xml .
RUN mvn -q -B dependency:go-offline
COPY src ./src
RUN mvn -q -B package -DskipTests

# Debian-based JRE (not Alpine): the DuckDB and SQLite drivers ship glibc native libraries.
FROM eclipse-temurin:21-jre
WORKDIR /app
COPY --from=build /build/target/api-*.jar app.jar

# market.duckdb is written by the engine and only read here; app.db is this service's own.
ENV DUCKDB_PATH=/data/market.duckdb \
    APP_DB_PATH=/appdata/app.db \
    ENGINE_BASE_URL=http://engine:8000
VOLUME /appdata

EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --start-period=40s --retries=5 \
  CMD bash -c 'exec 3<>/dev/tcp/localhost/8080 && echo -e "GET /api/status HTTP/1.0\r\n\r\n" >&3 && head -1 <&3 | grep -q " 200"'
ENTRYPOINT ["java", "-jar", "app.jar"]
