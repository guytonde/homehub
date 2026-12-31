#include <pthread.h>
#include <signal.h>

#include <cstdlib>
#include <iostream>
#include <string>

#include <grpcpp/generic/async_generic_service.h>
#include <grpcpp/grpcpp.h>
#include <grpcpp/health_check_service_interface.h>

int main() {
  const char* env_addr = std::getenv("LISTEN_ADDR");
  const std::string addr = env_addr ? env_addr : "0.0.0.0:50051";

  // Block SIGINT/SIGTERM before gRPC spawns threads so only sigwait sees them.
  sigset_t signals;
  sigemptyset(&signals);
  sigaddset(&signals, SIGINT);
  sigaddset(&signals, SIGTERM);
  pthread_sigmask(SIG_BLOCK, &signals, nullptr);

  grpc::EnableDefaultHealthCheckService(true);

  // gRPC won't start a server with no services of its own, and the built-in
  // health check doesn't count. This placeholder answers every call with
  // UNIMPLEMENTED until the real location API lands.
  grpc::CallbackGenericService placeholder;

  grpc::ServerBuilder builder;
  builder.AddListeningPort(addr, grpc::InsecureServerCredentials());
  builder.RegisterCallbackGenericService(&placeholder);
  auto server = builder.BuildAndStart();
  if (!server) {
    std::cerr << "failed to listen on " << addr << "\n";
    return 1;
  }
  std::cout << "location listening on " << addr << std::endl;

  int sig = 0;
  sigwait(&signals, &sig);
  std::cout << "shutting down" << std::endl;
  server->Shutdown();
  return 0;
}
