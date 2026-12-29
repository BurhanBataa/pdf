module.exports = {
    apps: [
        {
            name: "pdf-replace",
            script: "./run-web.sh",
            interpreter: "bash",
            cwd: __dirname,
            env: {
                PLAYWRIGHT_BROWSERS_PATH: __dirname + "/.playwright"
            },
            instances: 1,
            exec_mode: "fork",
            autorestart: true,
            watch: false,
            max_restarts: 20,
            time: true
        }
    ]
};
